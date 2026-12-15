"""Permissions, publication barriers, geometry and actual PDF layout regressions."""
import base64
import io
import unittest
from unittest.mock import patch
from pydantic import ValidationError
from PIL import Image
import test_api as fixture
import database
from core.letterhead_schema import Layout, default_layout
from core.letterhead_worker import page_background
from core.letterhead_worker import formatted_field
from core.letterhead_schema import TextField
from api.letterhead import sample_document, active_letterhead
from models.identity import AppConfiguration

class LetterheadAPI(unittest.TestCase):
    setUpClass=classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass=classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp=fixture.APIRegressionTests.setUp
    headers=fixture.APIRegressionTests.headers
    reserve_number=fixture.APIRegressionTests.reserve_number
    prepare_generated_invoice=fixture.APIRegressionTests.prepare_generated_invoice
    url='/api/v1/admin/letterhead'

    def get(self,user='admin'):
        return self.client.get(self.url,headers=self.headers(user))

    def save(self,revision=1,user='admin',layout=None):
        return self.client.put(self.url,headers=self.headers(user),json={'revision':revision,'name':'Testbriefpapier','layout':layout or default_layout().model_dump()})

    def preview(self,revision,user='admin'):
        with patch('api.letterhead.document_request',return_value={'pdf_base64':base64.b64encode(b'%PDF-test').decode()}):
            return self.client.post(self.url+'/preview',headers=self.headers(user),json={'revision':revision})

    def publish(self,revision,enabled=True,user='admin'):
        return self.client.post(self.url+'/publish',headers=self.headers(user),json={'revision':revision,'enabled':enabled})

    def test_admin_and_treasurer_can_edit_but_members_cannot_read_or_mutate(self):
        for user in ['member','outsider']:
            self.assertEqual(self.get(user).status_code,403)
            self.assertEqual(self.save(user=user).status_code,403)
            self.assertEqual(self.preview(1,user).status_code,403)
            self.assertEqual(self.publish(1,user=user).status_code,403)
            with patch('api.letterhead.document_request') as remote:
                response=self.client.post(self.url+'/source?revision=1',headers=self.headers(user),files={'file':('a.pdf',b'%PDF-1.4','application/pdf')})
                self.assertEqual(response.status_code,403);remote.assert_not_called()
        self.assertEqual(self.get('treasurer').status_code,200)
        self.assertEqual(self.save(user='treasurer').status_code,200)
        self.assertEqual(self.save(revision=2,user='admin').status_code,200)

    def test_publication_requires_current_successful_preview_and_invalidates_issuer(self):
        self.assertEqual(self.publish(1).status_code,409)
        self.assertEqual(self.save().status_code,200)
        self.assertEqual(self.preview(2).status_code,200)
        response=self.publish(2)
        self.assertEqual(response.status_code,200,response.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(AppConfiguration,1).revision,2)
            published=active_letterhead(db)
            self.assertEqual(published['provenance']['revision'],2)
        self.assertEqual(self.save(3).status_code,200)
        with database.SessionLocal() as db:
            self.assertEqual(active_letterhead(db),published)
        self.assertEqual(self.publish(4).status_code,409)
        self.assertEqual(self.publish(3,False).status_code,409)
        self.assertEqual(self.publish(4,False).status_code,200)
        with database.SessionLocal() as db:
            self.assertIsNone(active_letterhead(db))

    def test_preview_rechecks_revision_and_authorization_after_worker(self):
        self.save()
        def changed(*args,**kwargs):
            self.save(2)
            return {'pdf_base64':base64.b64encode(b'%PDF-test').decode()}
        with patch('api.letterhead.document_request',side_effect=changed):
            response=self.client.post(self.url+'/preview',headers=self.headers('admin'),json={'revision':2})
        self.assertEqual(response.status_code,409)
        self.assertIsNone(self.get().json()['preview_revision'])

    def test_invalid_geometry_unknown_tokens_and_small_frames_are_rejected(self):
        for field,value in [('x',200),('width',100),('y',float('inf'))]:
            layout=default_layout().model_dump();layout['first']['body'][field]=value
            with self.assertRaises(ValidationError): Layout.model_validate(layout)
        layout=default_layout().model_dump();layout['first']['fields'][0]['text']='{{__class__}}'
        self.assertEqual(self.save(layout=layout).status_code,422)
        layout=default_layout().model_dump();layout['first']['fields'][0]['y']=100
        self.assertEqual(self.save(layout=layout).status_code,422)

    def test_sample_data_is_canonical_and_has_following_page_content(self):
        doc=sample_document(None)
        self.assertEqual(len(doc.posten),16)
        self.assertEqual(doc.gross,800)

    def test_formatting_persists_and_requires_a_new_preview_before_publication(self):
        layout=default_layout().model_dump()
        field=layout['first']['fields'][2]
        field.update(text='{{organisation}}\nKontakt',runs=[
            {'text':'{{organisation}}','bold':True,'font_family':'arial','font_size':12},
            {'text':'\nKontakt','italic':True,'underline':True,'font_family':'mono','font_size':7.5}],
            font_family='serif',align='right',line_spacing=1.5)
        result=self.save(layout=layout)
        self.assertEqual(result.status_code,200,result.text)
        stored=result.json()['layout']['first']['fields'][2]
        self.assertTrue(stored['runs'][0]['bold'])
        self.assertTrue(stored['runs'][1]['italic'])
        self.assertEqual(stored['font_family'],'serif')
        self.assertEqual(stored['runs'][0]['font_family'],'arial')
        self.assertEqual(stored['runs'][0]['font_size'],12)
        self.assertEqual(stored['runs'][1]['font_size'],7.5)
        self.assertEqual(stored['align'],'right')
        self.assertEqual(stored['line_spacing'],1.5)
        self.assertEqual(self.preview(2).status_code,200)
        self.assertEqual(self.publish(2).status_code,200)
        layout['first']['fields'][2]['runs'][0]['bold']=False
        self.assertEqual(self.save(3,layout=layout).status_code,200)
        self.assertEqual(self.publish(4).status_code,409)
        with database.SessionLocal() as db:
            self.assertTrue(active_letterhead(db)['payload']['layout']['first']['fields'][2]['runs'][0]['bold'])

    def test_body_font_is_saved_published_and_previewed_without_changing_text_fields(self):
        legacy = default_layout().model_dump()
        legacy.pop('body_font_family')
        self.assertEqual(Layout.model_validate(legacy).body_font_family, 'sans')
        layout = default_layout().model_dump()
        layout['body_font_family'] = 'arial'
        response = self.save(layout=layout)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.get().json()['layout']['body_font_family'], 'arial')
        self.assertEqual(self.get().json()['layout']['first']['fields'][0]['font_family'], 'sans')
        def rendered(mode, **kwargs):
            self.assertEqual(kwargs['json']['letterhead']['layout']['body_font_family'], 'arial')
            return {'pdf_base64': base64.b64encode(b'%PDF-test').decode()}
        with patch('api.letterhead.document_request', side_effect=rendered):
            self.assertEqual(self.client.post(self.url+'/preview', headers=self.headers('admin'), json={'revision': 2}).status_code, 200)
        self.assertEqual(self.publish(2).status_code, 200)
        layout['body_font_family'] = 'serif'
        self.assertEqual(self.save(3, layout=layout).status_code, 200)
        self.assertEqual(self.publish(4).status_code, 409)
        with database.SessionLocal() as db:
            self.assertEqual(active_letterhead(db)['payload']['layout']['body_font_family'], 'arial')

    def test_body_font_rejects_paths_urls_and_unknown_values(self):
        for font in ['file:///etc/passwd', '../../font.ttf', 'url(https://example.org/font)', 'Arial', None]:
            layout = default_layout().model_dump()
            layout['body_font_family'] = font
            self.assertEqual(self.save(layout=layout).status_code, 422)
        self.assertEqual(self.get().json()['revision'], 1)

    def test_unknown_formatting_mismatched_text_and_invalid_styles_are_rejected(self):
        for changes in [dict(runs=[{'text':'different'}]),dict(align='justify'),dict(line_spacing=0),
                        dict(runs=[{'text':'{{absenderzeile}}','bold':'yes'}]),
                        dict(font_family='https://example.org/font.ttf'),
                        dict(runs=[{'text':'{{absenderzeile}}','font_family':'../../etc/passwd'}]),
                        dict(runs=[{'text':'{{absenderzeile}}','font_size':'12; color:red'}]),
                        dict(runs=[{'text':'{{absenderzeile}}','font_size':True}]),
                        dict(runs=[{'text':'{{absenderzeile}}','font_size':200}]),
                        dict(runs=[{'text':'{{absenderzeile}}','font_size':0}]),
                        dict(runs=[{'text':'{{absenderzeile}}','href':'file:///etc/passwd'}])]:
            layout=default_layout().model_dump()
            layout['first']['fields'][0].update(changes)
            response=self.save(layout=layout)
            self.assertEqual(response.status_code,422,response.text)
        self.assertEqual(self.get().json()['revision'],1)

    def test_rich_text_substitutes_split_tokens_then_escapes_all_untrusted_values(self):
        field=TextField(x=0,y=0,width=100,height=20,text='{{organisation}} <i>Literal</i>',runs=[
            {'text':'{{orga','bold':True},
            {'text':'nisation}}','italic':True},
            {'text':' <i>Literal</i>','underline':True}])
        rendered=formatted_field(field,{'organisation':'A & B\n<img src="file:///etc/passwd"/>'})
        self.assertEqual(rendered,'<b>A &amp; B<br/>&lt;img src=&quot;file:///etc/passwd&quot;/&gt;</b><u> &lt;i&gt;Literal&lt;/i&gt;</u>')

    def test_split_placeholders_use_only_validated_font_attributes_and_escaped_values(self):
        field=TextField(x=0,y=0,width=100,height=20,text='{{organisation}}',runs=[
            {'text':'{{orga','font_family':'serif','font_size':12,'bold':True},
            {'text':'nisation}}','font_family':'mono','font_size':8}])
        rendered=formatted_field(field,{'organisation':'<font name="file:///secret">A & B</font>'})
        self.assertEqual(rendered,'<font name="InvoiceSerif" size="12"><b>&lt;font name=&quot;file:///secret&quot;&gt;A &amp; B&lt;/font&gt;</b></font>')

    def test_uploaded_pages_are_private_and_revision_bound(self):
        out=io.BytesIO();Image.new('RGB',(1654,2339),'white').save(out,format='PNG')
        data=out.getvalue()
        with patch('api.letterhead.document_request',return_value={'pages':[base64.b64encode(data).decode()]}):
            response=self.client.post(self.url+'/source?revision=1',headers=self.headers('admin'),files={'file':('a.pdf',b'%PDF-1.4','application/pdf')})
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(response.json()['first_image']);self.assertFalse(response.json()['following_image'])
        path=self.url+'/image/first?revision=2'
        self.assertEqual(self.client.get(path,headers=self.headers('treasurer')).content,data)
        self.assertEqual(self.client.get(path,headers=self.headers('member')).status_code,403)
        self.assertEqual(self.client.get(self.url+'/image/first?revision=1',headers=self.headers('admin')).status_code,404)

    def test_active_template_is_used_and_its_version_persisted(self):
        from tests.invoice_samples import mock_generated
        from models.invoice import Invoice
        value=self.prepare_generated_invoice()
        self.save();self.preview(2);self.publish(2)
        value['issuer_revision']+=1
        def generated(doc,format_,template):
            self.assertEqual(template['layout'],default_layout().model_dump())
            return mock_generated(doc,format_)
        with patch('api.e_invoices_outgoing.generate_invoice_document',side_effect=generated):
            response=self.client.post('/api/v1/outgoing-e-invoices/invoice',headers=self.headers('member'),json=value)
        self.assertEqual(response.status_code,201,response.text)
        with database.SessionLocal() as db:
            item=db.get(Invoice,response.json()['id'])
            self.assertEqual(item.document_data['_artifacts']['letterhead']['revision'],2)
            original=bytes(item.file_blob)
        self.publish(3,False)
        with database.SessionLocal() as db:
            self.assertEqual(bytes(db.get(Invoice,response.json()['id']).file_blob),original)

    def test_template_change_during_generation_prevents_stale_save(self):
        from tests.invoice_samples import mock_generated
        from models.invoice import Invoice
        value=self.prepare_generated_invoice()
        self.save();self.preview(2);self.publish(2)
        value['issuer_revision']+=1
        def generated(doc,format_,template):
            self.assertEqual(self.publish(3,False).status_code,200)
            return mock_generated(doc,format_)
        with patch('api.e_invoices_outgoing.generate_invoice_document',side_effect=generated):
            response=self.client.post('/api/v1/outgoing-e-invoices/invoice',headers=self.headers('member'),json=value)
        self.assertEqual(response.status_code,409,response.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).count(),2)


class LetterheadRaster(unittest.TestCase):
    def test_cleared_text_pixels_are_removed_before_pdf_embedding(self):
        image=Image.new('RGB',(1654,2339),'black');out=io.BytesIO();image.save(out,format='PNG')
        reader=page_background(base64.b64encode(out.getvalue()).decode(),default_layout().first)
        safe=Image.frombytes('RGB',reader.getSize(),reader.getRGBData())
        self.assertEqual(safe.getpixel((500,1000)),(255,255,255))
        self.assertEqual(safe.getpixel((500,100)),(0,0,0))

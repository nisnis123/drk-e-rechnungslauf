"""Real isolated import, layout/overflow handling and hybrid PDF conformance."""
import base64
import io
import json
import subprocess
import tempfile
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET
import pikepdf
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.pagesizes import A4
from core.document_jobs import run_job, DocumentError
from core.letterhead_schema import default_layout
from core.invoice_document import InvoiceDocument
from core.invoice_pdf import invoice_pdf
from tests.invoice_samples import invoice_data


def background(pages=2):
    output=io.BytesIO();c=Canvas(output,pagesize=A4)
    for i in range(pages):
        c.setFillColorRGB(1 if i==0 else 0,0,1 if i else 0)
        c.rect(450,780,90,30,fill=1,stroke=0)
        c.drawString(70,500,'REMOVE THIS SAMPLE CONTENT')
        c.showPage()
    c.save();return output.getvalue()


def letterhead():
    images=run_job(background(),mode='letterhead_import',timeout=30)['pages']
    return {'layout':default_layout().model_dump(),'first_image':images[0],'following_image':images[1]}

class LetterheadWorkerTests(unittest.TestCase):
    def test_import_rasterizes_two_separate_pages_and_strips_metadata(self):
        from PIL import Image
        result=run_job(background(),mode='letterhead_import',timeout=30)
        self.assertEqual(result['page_count'],2)
        self.assertNotEqual(result['pages'][0],result['pages'][1])
        for encoded in result['pages']:
            image=Image.open(io.BytesIO(base64.b64decode(encoded)))
            self.assertEqual(image.format,'PNG')
            self.assertLessEqual(image.width,1700)
            self.assertFalse(image.info)

    def test_password_forms_actions_format_and_page_limits_are_rejected(self):
        cases=[(background(3),'LETTERHEAD_PAGES'),(b'not a PDF','DOCUMENT_INVALID')]
        for kind in ['encrypted','action','form','rotated','oversize']:
            output=io.BytesIO()
            with pikepdf.Pdf.open(io.BytesIO(background(1))) as pdf:
                options={}
                if kind=='encrypted': options['encryption']=pikepdf.Encryption(user='test-only',owner='test-only')
                elif kind=='action': pdf.Root.OpenAction=pikepdf.Dictionary(S=pikepdf.Name('/JavaScript'),JS='app.alert(1)')
                elif kind=='form': pdf.Root.AcroForm=pikepdf.Dictionary(Fields=pikepdf.Array())
                elif kind=='rotated': pdf.pages[0].obj.Rotate=90
                else: pdf.pages[0].obj.MediaBox=pikepdf.Array([0,0,50000,50000])
                pdf.save(output,**options)
            cases.append((output.getvalue(),'DOCUMENT_ENCRYPTED' if kind=='encrypted' else 'LETTERHEAD_FORMAT' if kind in {'rotated','oversize'} else 'DOCUMENT_INVALID'))
        for content,code in cases:
            with self.subTest(code=code),self.assertRaises(DocumentError) as error:
                run_job(content,mode='letterhead_import',timeout=30)
            self.assertEqual(error.exception.code,code)

    def test_paginated_content_headers_page_counts_and_no_original_text(self):
        value=letterhead()
        data=invoice_data()
        data['posten']=[dict(data['posten'][0],positionsnummer=str(i),beschreibung='Langer Positionstext & weitere Details. '*10) for i in range(1,13)]
        content=invoice_pdf(InvoiceDocument(**data),value)
        with pikepdf.Pdf.open(io.BytesIO(content)) as pdf:
            count=len(pdf.pages);self.assertGreater(count,2)
            self.assertFalse(pdf.attachments)
            self.assertTrue(all(not p.obj.get('/Annots') for p in pdf.pages))
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'invoice.pdf';path.write_bytes(content)
            text=subprocess.check_output(['pdftotext','-layout',str(path),'-']).decode()
        pages=text.split('\f')[:count]
        for i,page in enumerate(pages,1):
            self.assertIn(f'Seite {i} / {count}',page)
            if 'Positionstext' in page: self.assertIn('Pos.',page)
        self.assertNotIn('REMOVE THIS SAMPLE',text)
        self.assertIn(data['kunde_name'],text)

    def test_overflow_never_silently_truncates_and_markup_is_inert(self):
        value=letterhead()
        value['layout']['first']['fields'][1]['height']=3
        with self.assertRaises(DocumentError) as error:
            invoice_pdf(InvoiceDocument(**invoice_data()),value)
        self.assertEqual(error.exception.code,'LETTERHEAD_OVERFLOW')
        value['layout']['first']['fields'][1]['height']=29
        value['layout']['first']['fields'][0]['text']='<img src="file:///etc/passwd"/>'
        content=invoice_pdf(InvoiceDocument(**invoice_data()),value)
        with pikepdf.Pdf.open(io.BytesIO(content)) as pdf:
            self.assertFalse(pdf.attachments)
            self.assertFalse(any(p.obj.get('/Annots') for p in pdf.pages))

    def test_letterhead_hybrid_passes_pdfa_and_xml_validation(self):
        request={'format':'zugferd','document':invoice_data(),'letterhead':letterhead()}
        request['letterhead']['layout']['body_font_family']='arial'
        field=request['letterhead']['layout']['first']['fields'][2]
        field.update(text='{{organisation}}\n{{anschrift}}\n{{kontakt}}',runs=[
            {'text':'{{organisation}}','bold':True,'font_family':'arial','font_size':8},
            {'text':'\n{{anschrift}}','italic':True,'font_family':'mono','font_size':6.5},
            {'text':'\n{{kontakt}}','bold':True,'italic':True,'underline':True,'font_family':'sans','font_size':7}])
        result=run_job(json.dumps(request).encode(),mode='generate',timeout=120)
        self.assertTrue(result['generated'],result.get('pruefbericht'))
        self.assertTrue(result['pruefbericht']['pdfa_valid'])
        self.assertTrue(result['pruefbericht']['xml_valid'])

    def test_body_font_applies_to_all_invoice_content_and_following_pages(self):
        data=invoice_data()
        data['posten']=[dict(data['posten'][0], positionsnummer=str(i),
            beschreibung='Positionstext mit ausreichend Inhalt für mehrere Seiten. '*6) for i in range(1,13)]
        for family, expected in [('arial','Arial'),('sans','DejaVuSans'),('serif','DejaVuSerif'),('mono','DejaVuSansMono')]:
            with self.subTest(family=family):
                layout=default_layout().model_dump()
                layout['body_font_family']=family
                layout['first']['fields']=[dict(x=20,y=5,width=170,height=10,text='FREIES-TEXTFELD',font_family='sans')]
                layout['following']['fields']=[]
                content=invoice_pdf(InvoiceDocument(**data),{'layout':layout})
                with tempfile.TemporaryDirectory() as folder:
                    path=Path(folder)/'body.pdf';path.write_bytes(content)
                    xml=subprocess.check_output(['pdftohtml','-xml','-i','-stdout','-zoom','1',str(path)])
                root=ET.fromstring(xml)
                self.assertGreater(len(root.findall('page')),1)
                fonts={f.get('id'):f.get('family') for f in root.findall('.//fontspec')}
                texts=root.findall('.//text')
                found='\n'.join(''.join(t.itertext()) for t in texts)
                for label in ['Rechnung '+data['rechnungsnummer'],'Nettobetrag','Zu zahlen','Kontoverbindung','Pos.']:
                    self.assertIn(label,found)
                for text in texts:
                    label=''.join(text.itertext()).strip()
                    if label:
                        self.assertIn('DejaVuSans' if label=='FREIES-TEXTFELD' else expected, fonts[text.get('font')],label)

    def test_real_font_faces_and_black_invoice_and_correction_titles_in_both_layouts(self):
        value=letterhead()
        field=value['layout']['first']['fields'][2]
        field.update(text='{{organisation}}\n{{anschrift}}\n{{kontakt}}',runs=[
            {'text':'{{organisation}}','bold':True}, {'text':'\n{{anschrift}}','italic':True},
            {'text':'\n{{kontakt}}','bold':True,'italic':True,'underline':True}],align='right',line_spacing=1.5)
        data=invoice_data()
        for template in (None,value):
            for kind,label,size in [('380','Rechnung','11'),('381','Gutschrift','16')]:
                data['dokumenttyp']=kind
                data['bezugsrechnung']='ORIGINAL-001' if kind=='381' else None
                content=invoice_pdf(InvoiceDocument(**data),template)
                with pikepdf.Pdf.open(io.BytesIO(content)) as pdf:
                    fonts={str(font.BaseFont) for p in pdf.pages for font in p.Resources.Font.values()}
                    if template:
                        self.assertTrue(any('DejaVuSans-Oblique' in name for name in fonts),fonts)
                        self.assertTrue(any('DejaVuSans-BoldOblique' in name for name in fonts),fonts)
                with tempfile.TemporaryDirectory() as folder:
                    path=Path(folder)/'invoice.pdf';path.write_bytes(content)
                    xml=subprocess.check_output(['pdftohtml','-xml','-i','-stdout','-zoom','1',str(path)])
                root=ET.fromstring(xml)
                subjects=[t for t in root.findall('.//text') if ''.join(t.itertext())==label+' '+data['rechnungsnummer']]
                self.assertEqual(len(subjects),1)
                font=next(f for f in root.findall('.//fontspec') if f.get('id')==subjects[0].get('font'))
                self.assertEqual(font.get('color'),'#000000')
                self.assertEqual(font.get('size'),size)
                self.assertIsNotNone(subjects[0].find('b'))

    def test_missing_placeholders_never_remove_required_address_data(self):
        value=letterhead()
        value['layout']['first']['fields']=[dict(x=20,y=10,width=120,height=10,text='empfaenger is ordinary text',font_size=8)]
        data=invoice_data()
        content=invoice_pdf(InvoiceDocument(**data),value)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'invoice.pdf';path.write_bytes(content)
            text=subprocess.check_output(['pdftotext',str(path),'-']).decode()
        for key in ['kunde_name','kunde_adresse','lieferant_name','lieferant_adresse']:
            self.assertIn(data[key],text)

    def test_every_font_style_is_embedded_and_large_inline_text_obeys_frame_limits(self):
        value={'layout':default_layout().model_dump()}
        field=value['layout']['first']['fields'][0]
        runs=[]
        for family in ['sans','serif','mono','arial']:
            for bold,italic in [(False,False),(True,False),(False,True),(True,True)]:
                runs.append(dict(text='Schrift ',font_family=family,font_size=12 if bold else 9,
                                 bold=bold,italic=italic))
            runs.append(dict(text='\n'))
        field.update(x=20,y=5,width=175,height=35,text=''.join(r['text'] for r in runs),runs=runs,font_family='serif')
        content=invoice_pdf(InvoiceDocument(**invoice_data()),value)
        with pikepdf.Pdf.open(io.BytesIO(content)) as pdf:
            fonts={str(f.BaseFont).split('+')[-1]:f for p in pdf.pages for f in p.Resources.Font.values()}
            for name in ['DejaVuSans','DejaVuSans-Bold','DejaVuSans-Oblique','DejaVuSans-BoldOblique',
                         'DejaVuSerif','DejaVuSerif-Bold','DejaVuSerif-Italic','DejaVuSerif-BoldItalic',
                         'DejaVuSansMono','DejaVuSansMono-Bold','DejaVuSansMono-Oblique','DejaVuSansMono-BoldOblique',
                         'ArialMT','Arial-BoldMT','Arial-ItalicMT','Arial-BoldItalicMT']:
                self.assertIn(name,fonts)
                self.assertIn('/FontFile2',fonts[name].FontDescriptor)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'invoice.pdf';path.write_bytes(content)
            xml=subprocess.check_output(['pdftohtml','-xml','-i','-stdout','-zoom','1',str(path)])
        sizes={font.get('size') for font in ET.fromstring(xml).findall('.//fontspec')}
        self.assertTrue({'9','12'}.issubset(sizes),sizes)
        field.update(height=3)
        with self.assertRaises(DocumentError) as error:
            invoice_pdf(InvoiceDocument(**invoice_data()),value)
        self.assertEqual(error.exception.code,'LETTERHEAD_OVERFLOW')

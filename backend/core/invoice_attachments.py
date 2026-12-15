"""Choose the mail attachments without changing stored document pairs."""
from email import policy
from email.parser import BytesParser

from fastapi import HTTPException


def workflow_documents(db, invoice, step_id):
    """Keep the draft and the outgoing MIME message in the same stable order."""
    from core.invoice_balance import REMINDERS, outgoing_credits
    from models.invoice_correction import OutgoingCredit
    if step_id not in REMINDERS:
        return [invoice]
    credits = outgoing_credits(db, invoice).filter_by(state='issued').order_by(
        OutgoingCredit.issued_at, OutgoingCredit.id)
    return [invoice, *credits]


def additional_file(invoice, choice=None):
    """Use the per-message override, otherwise the invoice's saved preference."""
    if choice is not None:
        return choice
    return (invoice.dispatch_data or {}).get('include_additional_file', False)


def document_parts(document):
    # The first part is the complete electronic invoice. The other is optional.
    if document.document_format == 'xrechnung':
        return 'xml', 'pdf'
    if document.document_format == 'zugferd':
        return 'pdf', 'xml'
    raise HTTPException(409, 'Für diesen Beleg fehlt eine versandfähige E-Rechnung.')


def attachment_options(documents, include_additional_file):
    primary, extra = [], []
    for doc in documents:
        first, second = document_parts(doc)
        names = {'pdf': doc.file_name, 'xml': doc.xml_name}
        primary.append(names[first])
        extra.append(names[second])
    return {'attachments': primary + extra if include_additional_file else primary,
            'attachment_options': {'primary': primary, 'additional': extra,
                                   'include_additional_file': include_additional_file}}


def attach_documents(mail, documents, include_additional_file):
    """Build the same MIME parts for both SMTP and Microsoft Graph."""
    for index in range(2 if include_additional_file else 1):
        for doc in documents:
            if document_parts(doc)[index] == 'xml':
                mail.add_document(doc.xml_name, doc.xml_blob)
            else:
                mail.add_document(doc.file_name, doc.file_blob)


def sent_files(mail):
    """Read the actual outbox message, including old two-file submissions."""
    message = BytesParser(policy=policy.default).parsebytes(mail.message)
    return [part.get_filename() for part in message.iter_attachments() if part.get_filename()]

"""Conservative adapters for digest-pinned, offline third-party validators.

Only called by a resource-limited worker in the private document container.
No HTML reports or validator stdout/stderr are returned to the browser.
"""
from datetime import datetime, timezone
import base64
import hashlib
from pathlib import Path
import re
import subprocess

from lxml import etree

from core.einvoice_extract import NS, ROOTS, extract_pdf, text, xml_root

ROOT = Path("/opt/validation")
MAX_REPORT = 8 * 1024 * 1024
REP = {"rep": "http://www.xoev.de/de/validator/varl/1",
       "s": "http://www.xoev.de/de/validator/framework/1/scenarios"}
JAVA = ["java", "-Xms32m", "-Xmx256m", "-XX:MaxMetaspaceSize=128m",
        "-XX:CompressedClassSpaceSize=32m", "-XX:ReservedCodeCacheSize=64m",
        "-XX:ActiveProcessorCount=1", "-XX:+UseSerialGC", "-Xss512k",
        "-Djava.awt.headless=true", "-Djavax.xml.accessExternalDTD=",
        "-Djavax.xml.accessExternalSchema=file", "-Djavax.xml.accessExternalStylesheet=file"]


def parse_report(data):
    if not data or len(data) > MAX_REPORT:
        raise ValueError("Report size")
    root = etree.fromstring(data, parser=etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, recover=False))
    if root.getroottree().docinfo.doctype or any(isinstance(x, etree._Entity) for x in root.iter()):
        raise ValueError("Unsafe report")
    return root


def issue(severity, code, message, location=None):
    if severity == "notice":
        severity = "information"  # Mustang's optional rules for other profiles.
        message = "Zusätzlicher, für dieses Profil nicht verpflichtender Hinweis: " + message
    severity = severity if severity in {"error", "warning", "information", "fatal", "exception"} else "error"
    return {"severity": severity, "code": (code or "VALIDATION")[:100],
            "message": " ".join(message.split())[:1000], "location": (location or "")[:1000]}


def kosit_report(data, returncode):
    root = parse_report(data)
    if root.tag != "{" + REP["rep"] + "}report":
        raise ValueError("Unexpected report")
    matches = root.findall("rep:scenarioMatched", REP)
    if not matches:
        return {"status": "nicht_unterstuetzt", "issues": [issue("warning", "PROFILE_UNSUPPORTED", "Für diese Profilkennung ist kein passender KoSIT-Prüfsatz verfügbar.")]}
    if len(matches) != 1:
        raise ValueError("Ambiguous report")
    issues = [issue(node.get("level"), node.get("code"), "".join(node.itertext()), node.get("xpathLocation"))
              for node in matches[0].findall("rep:validationStepResult/rep:message", REP)]
    steps = matches[0].findall("rep:validationStepResult", REP)
    accepted = root.find("rep:assessment/rep:accept", REP) is not None
    has_xsd = any(s.get("id") == "val-xsd" for s in steps)
    has_schematron = any((s.get("id") or "").startswith("val-sch.") for s in steps)
    valid = (returncode == 0 and root.get("valid") == "true" and accepted and has_xsd and has_schematron
             and all(s.get("valid") == "true" for s in steps)
             and not any(x["severity"] in {"error", "fatal", "exception"} for x in issues))
    status = "gueltig" if valid else "ungueltig"
    if any(x["severity"] == "exception" for x in issues):
        status = "fehler"
    return {"status": status, "xml_valid": valid, "scenario": matches[0].findtext("s:scenario/s:name", namespaces=REP),
            "issues": issues[:100], "issue_count": len(issues), "issues_truncated": len(issues) > 100}


def mustang_report(data, returncode, *, pdf):
    root = parse_report(data)
    if root.tag != "validation":
        raise ValueError("Unexpected report")
    issues = []
    xml_issues = []
    # Mustang reports a document-level extraction exception when the PDF lacks
    # the required hybrid metadata. Only this exact, corroborated format failure
    # is recoverable; unknown exceptions and interrupted processes stay failures.
    packaging_failure = (pdf and returncode >= 0 and root.find('xml') is None
        and root.find("pdf/summary[@status='invalid']") is not None
        and any(node.get('type') == code and (node.text or '').strip() == message
                for node in root.findall('pdf/messages/error')
                for code, message in [('17', 'Invalid XMP Metadata not found'), ('23', 'Not a PDF/A-3')]))
    for parent in [root, root.find("pdf"), root.find("xml")]:
        if parent is None:
            continue
        for node in parent.findall("messages/*"):
            message = "".join(node.itertext())
            rule = re.search(r"\[ID ([A-Za-z0-9_.:-]{1,100})\]", message)
            item = issue(node.tag, rule.group(1) if rule else node.get("type"), message, node.get("location"))
            if parent.tag == 'pdf' and node.tag == 'error':
                if node.get('type') == '17' and message.strip() == 'Invalid XMP Metadata not found':
                    item['code'] = 'PDF_A_XMP_MISSING'
                elif node.get('type') == '23' and message.strip() == 'Not a PDF/A-3':
                    item['code'] = 'PDF_A_NOT_LEVEL_3'
            if (packaging_failure and parent is root and node.tag == 'exception' and node.get('type') == '17'
                    and message.strip() == 'XML could not be extracted'):
                item['severity'], item['code'] = 'error', 'PDF_XML_EMBEDDING_INVALID'
            issues.append(item)
            if parent.tag == "xml":
                xml_issues.append(item)
    xml_valid = root.find("xml/summary[@status='valid']") is not None
    try:
        rules_ran = int(root.findtext("xml/info/rules/fired", "0")) > 0
    except ValueError:
        rules_ran = False
    xml_valid = xml_valid and rules_ran and not any(
        x["severity"] in {"error", "fatal", "exception"} for x in xml_issues)
    overall = root.find("summary[@status='valid']") is not None
    pdf_valid, flavour = None, None
    if pdf:
        pdf_part = root.find("pdf")
        # Mustang's CLI exit code alone is insufficient: its final context may
        # reflect only XML. Require both sections AND veraPDF's explicit result.
        evidence = (pdf_part.text or "").strip() if pdf_part is not None else ""
        match = re.fullmatch(
            r"ValidationResult \[flavour=(3[abu]), totalAssertions=[1-9][0-9]*, assertions=\[\], isCompliant=true\]",
            evidence)
        flavour = match.group(1) if match else None
        pdf_valid = root.find("pdf/summary[@status='valid']") is not None and flavour is not None
        if not pdf_valid:
            # veraPDF failures live in PDF text, not Mustang's messages. Keep
            # the strict positive proof above; these diagnostics never grant
            # conformance and never expose raw PDF/validator content as HTML.
            failed_pdfa = re.fullmatch(
                r"ValidationResult \[flavour=(3[abu]), totalAssertions=[1-9][0-9]*, assertions=\[.*\], isCompliant=false\]",
                evidence, re.DOTALL)
            if failed_pdfa:
                flavour = failed_pdfa.group(1)
                detail_count = len(issues)
                if "errorMessage=The font program is not embedded" in evidence:
                    issues.append(issue("error", "PDF_A_FONT_NOT_EMBEDDED",
                        "Mindestens eine verwendete Schrift ist nicht im PDF eingebettet. Die Darstellung kann auf anderen Geräten abweichen."))
                if "errorMessage=A dictionary of Link annotation does not contain F key" in evidence:
                    issues.append(issue("error", "PDF_A_LINK_FLAGS_MISSING",
                        "Einem Link im PDF fehlt das für PDF/A erforderliche F-Attribut (Anzeige- und Druckeigenschaften)."))
                if len(issues) == detail_count:
                    issues.append(issue("error", "PDF_A_NONCOMPLIANT",
                        "Der PDF-Teil erfüllt die PDF/A-3-Anforderungen nicht. Das Ergebnis der eingebetteten XML wird separat ausgewiesen."))
            else:
                issues.append(issue("error", "PDF_A_NOT_CONFIRMED",
                    "Für den PDF-Teil liegt kein eindeutiger erfolgreicher PDF/A-3-Nachweis vor. Die technische Gültigkeit kann nicht bestätigt werden."))
    valid = (returncode == 0 and overall and xml_valid and rules_ran and (not pdf or pdf_valid)
             and not any(x["severity"] in {"error", "fatal", "exception"} for x in issues))
    status = "gueltig" if valid else "ungueltig"
    if returncode < 0 or any(x["severity"] == "exception" for x in issues):
        status = "fehler"
    return {"status": status, "xml_valid": xml_valid, "pdfa_valid": pdf_valid, "pdfa_flavour": flavour,
            "profile": root.findtext("xml/info/profile"),
            "issues": issues[:100], "issue_count": len(issues), "issues_truncated": len(issues) > 100}


def read_report(path):
    if not path.is_file() or path.stat().st_size > MAX_REPORT:
        raise ValueError("Missing or oversized report")
    return path.read_bytes()


def validate_document(data):
    pdf = data.startswith(b"%PDF-")
    extracted = None
    if pdf:
        extracted = extract_pdf(data)  # Apply the same XML/attachment/XMP ambiguity limits.
    source = Path("invoice.pdf" if pdf else "invoice.xml")
    source.write_bytes(data)
    profile = None
    if not pdf:
        root = xml_root(data)
        if root.tag not in ROOTS:
            return {"status": "nicht_unterstuetzt", "issues": [issue("warning", "FORMAT_UNSUPPORTED", "Keine unterstützte Rechnungs-XML erkannt.")]}
        cii = root.tag == "{" + NS["rsm"] + "}CrossIndustryInvoice"
        profile = text(root, "rsm:ExchangedDocumentContext/ram:GuidelineSpecifiedDocumentContextParameter/ram:ID" if cii else "cbc:CustomizationID")
        kosit = not cii or bool(profile and "urn:xeinkauf.de:kosit:xrechnung" in profile)
    else:
        kosit = False
    engine = "KoSIT" if kosit else "Mustang"
    version = "1.6.3" if kosit else "2.26.0 + dependency rebuild 1"
    base = {"engine": engine, "engine_version": version,
            "rules_version": "XRechnung 3.0.2 / 2026-08-31" if kosit else "ZUGFeRD 2.5.2 / Factur-X 1.09.2",
            "input_sha256": hashlib.sha256(data).hexdigest(), "profile": profile,
            "checked_at": datetime.now(timezone.utc).isoformat(), "scope": "hybrid_pdf" if pdf else "xml"}
    try:
        manifest = (ROOT / "manifest.json").read_bytes()
        base["validator_manifest_sha256"] = hashlib.sha256(manifest).hexdigest()
        stdout = Path("validator.stdout")
        if kosit:
            configuration = ROOT / "kosit/configuration"
            command = JAVA + ["-jar", str(ROOT / "kosit/validator.jar"), "-s", str(configuration / "scenarios.xml"),
                              "-r", str(configuration), "-o", str(Path.cwd()), str(source.resolve())]
        else:
            command = JAVA + ["-jar", str(ROOT / "mustang/validator.jar"), "--action", "validate",
                              "--disable-file-logging", "--source", str(source.resolve())]
        with stdout.open("wb") as output:
            process = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                                     check=False)  # outer supervisor owns the complete process-group deadline
        if kosit:
            raw = read_report(Path("invoice-report.xml"))
            report = kosit_report(raw, process.returncode)
        else:
            raw = read_report(stdout)
            report = mustang_report(raw, process.returncode, pdf=pdf)
        actual_profile = report.get("profile") or profile or ""
        partial = actual_profile.lower().endswith((":minimum", ":basicwl"))
        result = {**base, **report, "partial_profile": partial,
                  "report_sha256": hashlib.sha256(raw).hexdigest()}
        if (pdf and result['status'] == 'ungueltig' and extracted.get('_xml_base64')
                and any(item['code'] == 'PDF_XML_EMBEDDING_INVALID' for item in result['issues'])):
            xml = base64.b64decode(extracted['_xml_base64'], validate=True)
            if hashlib.sha256(xml).hexdigest() != extracted.get('xml_sha256'):
                raise ValueError('Embedded XML digest mismatch')
            # Reuse the bounded offline validation path, once, on the exact XML
            # extracted from this original. Its own report/hash remain separate.
            xml_report = validate_document(xml)
            result['embedded_xml_report'] = xml_report
            result['xml_valid'] = xml_report['status'] == 'gueltig' and xml_report.get('xml_valid') is True
            result['profile'] = xml_report.get('profile')
            result['partial_profile'] = xml_report.get('partial_profile', False)
            if xml_report['status'] == 'fehler':
                result['status'] = 'fehler'
            separate = issue('information', 'XML_VALIDATED_SEPARATELY',
                'Die eingebettete Rechnungs-XML wurde unabhängig vom PDF-Format separat geprüft. '
                'Die PDF-Konformitätsmängel bleiben bestehen.')
            issues = [*result['issues'], separate, *xml_report.get('issues', [])]
            result['issue_count'] = result.get('issue_count', len(result['issues'])) + 1 + xml_report.get('issue_count', len(xml_report.get('issues', [])))
            result['issues_truncated'] = result.get('issues_truncated', False) or xml_report.get('issues_truncated', False) or len(issues) > 100
            result['issues'] = issues[:100]
        return result
    except (OSError, ValueError, etree.XMLSyntaxError):
        return {**base, "status": "fehler", "issues": [issue("error", "VALIDATOR_UNAVAILABLE", "Die Konformitätsprüfung konnte nicht abgeschlossen werden. Bitte erneut versuchen.")]}

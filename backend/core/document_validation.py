"""Conservative adapters for digest-pinned, offline third-party validators.

Only called by a resource-limited worker in the private document container.
No HTML reports or validator stdout/stderr are returned to the browser.
"""
from datetime import datetime, timezone
import base64
import hashlib
import json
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


def single(parent, path):
    nodes = parent.findall(path) if parent is not None else []
    return nodes[0] if len(nodes) == 1 else None


def summary_status(parent):
    summary = single(parent, "summary")
    return summary.get("status") if summary is not None else None


def pdfa_evidence(pdf):
    """Only trust a single completed veraPDF job with consistent batch counts."""
    report = single(pdf, "report")
    job = single(single(report, "jobs"), "job")
    validation = single(job, "validationReport")
    details = single(validation, "details")
    batch = single(report, "batchSummary")
    counts = single(batch, "validationReports")
    if details is None or counts is None or validation.get("jobEndStatus") != "normal":
        return None, None
    if (batch.get("totalJobs") != "1" or counts.get("failedJobs") != "0"
            or any(batch.get(k) != "0" for k in ("failedToParse", "encrypted", "outOfMemory", "veraExceptions"))):
        return None, None
    flavour = re.fullmatch(r"PDF/A-(3[abu]) validation profile", validation.get("profileName", ""))
    if not flavour:
        return None, None
    state = (validation.get("isCompliant"), counts.get("compliant"), counts.get("nonCompliant"), summary_status(pdf))
    if (state == ("true", "1", "0", "valid")
            and all(re.fullmatch(r"[1-9][0-9]*", details.get(k, "")) for k in ("passedRules", "passedChecks"))
            and all(details.get(k) == "0" for k in ("failedRules", "failedChecks"))
            and not len(details)):
        return flavour.group(1), True
    if (state == ("false", "0", "1", "invalid")
            and all(re.fullmatch(r"[1-9][0-9]*", details.get(k, "")) for k in ("failedRules", "failedChecks"))):
        return flavour.group(1), False
    return None, None


def pdfa_result(pdf, issues):
    # The CLI can exit successfully with an invalid PDF and a valid XML.
    flavour, compliant = pdfa_evidence(pdf)
    if compliant is None:
        issues.append(issue("error", "PDF_A_NOT_CONFIRMED",
            "Für den PDF-Teil liegt kein eindeutiger PDF/A-3-Nachweis vor. Die technische Gültigkeit kann nicht bestätigt werden."))
    elif not compliant:
        # Match only structured failed checks, never context strings from the original.
        messages = {node.text for node in pdf.findall(
            "report/jobs/job/validationReport/details/rule[@status='failed']/check[@status='failed']/errorMessage")}
        if "The font program is not embedded" in messages:
            issues.append(issue("error", "PDF_A_FONT_NOT_EMBEDDED",
                "Mindestens eine verwendete Schrift ist nicht im PDF eingebettet. Die Darstellung kann auf anderen Geräten abweichen."))
        if "A dictionary of Link annotation does not contain F key" in messages:
            issues.append(issue("error", "PDF_A_LINK_FLAGS_MISSING",
                "Einem Link im PDF fehlt das für PDF/A erforderliche F-Attribut (Anzeige- und Druckeigenschaften)."))
        if not messages or messages - {"The font program is not embedded", "A dictionary of Link annotation does not contain F key"}:
            issues.append(issue("error", "PDF_A_NONCOMPLIANT",
                "Der PDF-Teil erfüllt die PDF/A-3-Anforderungen nicht. Das Ergebnis der eingebetteten XML wird separat ausgewiesen."))
    return compliant is True, flavour


def mustang_report(data, returncode, *, pdf, expected_version=None):
    root = parse_report(data)
    if root.tag != "validation" or any(len(root.findall(key)) > 1 for key in ("pdf", "xml", "summary")):
        raise ValueError("Unexpected report")
    if expected_version and root.find("xml") is not None:
        validator = single(root, "xml/info/validator")
        if validator is None or validator.get("version") != expected_version:
            raise ValueError("Unexpected Mustang version")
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
    xml_valid = summary_status(root.find("xml")) == "valid"
    try:
        rules_ran = int(root.findtext("xml/info/rules/fired", "0")) > 0
    except ValueError:
        rules_ran = False
    xml_valid = xml_valid and rules_ran and not any(
        x["severity"] in {"error", "fatal", "exception"} for x in xml_issues)
    overall = summary_status(root) == "valid"
    pdf_valid, flavour = pdfa_result(root.find("pdf"), issues) if pdf else (None, None)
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
    base = {"engine": engine,
            "input_sha256": hashlib.sha256(data).hexdigest(), "profile": profile,
            "checked_at": datetime.now(timezone.utc).isoformat(), "scope": "hybrid_pdf" if pdf else "xml"}
    try:
        manifest = (ROOT / "manifest.json").read_bytes()
        base["validator_manifest_sha256"] = hashlib.sha256(manifest).hexdigest()
        stdout = Path("validator.stdout")
        if kosit:
            base.update(engine_version="1.6.3", rules_version="XRechnung 3.0.2 / 2026-08-31")
            configuration = ROOT / "kosit/configuration"
            command = JAVA + ["-jar", str(ROOT / "kosit/validator.jar"), "-s", str(configuration / "scenarios.xml"),
                              "-r", str(configuration), "-o", str(Path.cwd()), str(source.resolve())]
        else:
            vendor, = (item for item in json.loads(manifest)["artifacts"] if item["name"] == "mustang-validator")
            base.update(engine_version=f"{vendor['version']} + dependency rebuild {vendor['rebuild']}",
                        rules_version=vendor["rules_version"])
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
            report = mustang_report(raw, process.returncode, pdf=pdf, expected_version=vendor["version"])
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
    except (OSError, ValueError, KeyError, TypeError, etree.XMLSyntaxError):
        return {**base, "status": "fehler", "issues": [issue("error", "VALIDATOR_UNAVAILABLE", "Die Konformitätsprüfung konnte nicht abgeschlossen werden. Bitte erneut versuchen.")]}

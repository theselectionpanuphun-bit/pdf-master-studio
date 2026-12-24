"""Digital signatures (PAdES, offline): sign with a .pfx/.p12 file, check signatures, make a test certificate."""
from __future__ import annotations

import datetime as dt
import io
import logging
import ssl
import sys
from functools import lru_cache
from pathlib import Path

import pymupdf
from pydantic import BaseModel, Field

from shared.exceptions import OperationError

from . import content as C
from .objects import Box, TextStyle, add_image, add_text
from .shaping import FontEmbedder

for _n in ("pyhanko", "pyhanko_certvalidator"):  # their messages may name the signer
    logging.getLogger(_n).setLevel(logging.CRITICAL)


class SignParams(BaseModel):
    page: int | None = None  # with `box`: where the visible mark goes; None = invisible signature
    box: Box | None = None
    reason: str = Field("", max_length=200)
    location: str = Field("", max_length=200)
    show_text: bool = True


def load_signer(pfx: bytes, password: str):
    from pyhanko.sign import signers

    try:
        s = signers.SimpleSigner.load_pkcs12_data(pfx, other_certs=[], passphrase=password.encode("utf-8"))
        if s is None or s.signing_cert is None:
            raise ValueError
    except Exception as e:
        raise OperationError("เปิดไฟล์ใบรับรองไม่ได้ รหัสผ่านอาจไม่ถูกต้อง หรือไม่ใช่ไฟล์ .pfx/.p12 ที่มีกุญแจส่วนตัว") from e
    return s


def _cert_info(cert) -> dict:
    sub, iss = cert.subject.native, cert.issuer.native
    pick = lambda d: d.get("common_name") or d.get("organization_name") or cert.subject.human_friendly  # noqa: E731
    one = lambda v: ", ".join(v) if isinstance(v, list) else str(v)  # noqa: E731
    return {"name": one(pick(sub)), "issuer": one(pick(iss)), "self_signed": cert.subject == cert.issuer,
            "valid_from": cert.not_valid_before.isoformat(), "valid_to": cert.not_valid_after.isoformat()}


def certificate(pfx: bytes, password: str) -> dict:
    return _cert_info(load_signer(pfx, password).signing_cert)


def _stamp(size: tuple[float, float], turn: int, lines: list[str], image: bytes | None) -> bytes:
    """The visible mark as a one-page PDF. `turn` counters the page's own rotation."""
    w, h = size
    d = pymupdf.open()
    p = d.new_page(width=w, height=h)
    emb, warnings = FontEmbedder(d), set()
    text = "\n".join(lines)
    left = 0.0
    if image:
        iw = w * (0.42 if text else 1)
        pm = pymupdf.Pixmap(image)
        k = min(iw * 0.94 / pm.width, h * 0.94 / pm.height)
        add_image(p, image, Box(x=(iw - pm.width * k) / 2, y=(h - pm.height * k) / 2, w=pm.width * k, h=pm.height * k))
        left = iw if text else 0
    if text:
        from .objects import text_ops

        tw = w - left
        for width, smallest in ((None, 9), (tw, 3)):  # unbroken lines if they stay readable, else wrap
            size_ = 24.0
            while size_ > smallest:
                st = TextStyle(size=size_, padding=2)
                _, nw, nh = text_ops(p, emb, text, st, width, set())
                if nh <= h and nw <= tw + 0.01:
                    break
                size_ -= 0.5
            else:
                continue
            break
        add_text(p, text, Box(x=left, y=0, w=tw, h=h), st, emb, warnings)
    emb.finish()
    if turn % 360:
        out = pymupdf.open()
        q = out.new_page(width=h if turn % 180 else w, height=w if turn % 180 else h)
        q.show_pdf_page(q.rect, pymupdf.open("pdf", d.tobytes()), 0, rotate=turn % 360)
        d = out
    return d.tobytes(garbage=3, deflate=True)


def sign(src: Path, out: Path, pfx: bytes, password: str, p: SignParams, image: bytes | None = None) -> dict:
    """Append a signature to `src`. Earlier signatures stay valid because nothing before it is rewritten."""
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers
    from pyhanko.stamp import StaticStampStyle

    signer = load_signer(pfx, password)
    info, now = _cert_info(signer.signing_cert), dt.datetime.now().astimezone()
    warnings = []
    if not signer.signing_cert.not_valid_before <= now <= signer.signing_cert.not_valid_after:
        raise OperationError("ใบรับรองนี้หมดอายุแล้วหรือยังไม่ถึงวันเริ่มใช้ จึงลงลายเซ็นไม่ได้")
    if info["self_signed"]:
        warnings.append("ใบรับรองนี้สร้างเอง โปรแกรมอื่นจะแสดงว่ายังไม่น่าเชื่อถือ จนกว่าผู้รับจะเลือกเชื่อถือใบรับรองนี้")
    box, style, page_no = None, None, 0
    with pymupdf.open(src) as d:
        taken = {w.field_name for pg in d for w in pg.widgets() or ()}
        if p.box:
            if not p.page or not 1 <= p.page <= d.page_count:
                raise OperationError("หมายเลขหน้าไม่ถูกต้อง")
            page = d[p.page - 1]
            v = pymupdf.Rect(p.box.x, p.box.y, p.box.x + p.box.w, p.box.y + p.box.h) & \
                pymupdf.Rect(0, 0, page.rect.width, page.rect.height)
            if v.is_empty or v.width < 20 or v.height < 10:
                raise OperationError("กรอบลายเซ็นเล็กเกินไปหรืออยู่นอกหน้า")
            r = v * C.view_to_pdf(page)
            box, page_no, turn = tuple(round(x) for x in (r.x0, r.y0, r.x1, r.y1)), p.page - 1, page.rotation
            lines = []
            if p.show_text:
                be = now.year + 543
                lines = [f"ลงนามโดย {info['name']}", f"วันที่ {now:%d/%m}/{be} เวลา {now:%H:%M} น."]
                lines += [f"เหตุผล: {p.reason}"] * bool(p.reason) + [f"สถานที่: {p.location}"] * bool(p.location)
            if not lines and not image:
                raise OperationError("ลายเซ็นที่มองเห็นต้องมีข้อความหรือรูป")
            stamp = _stamp((v.width, v.height), turn, lines, image)
    n = 1
    while f"PMS_Signature_{n}" in taken:
        n += 1
    name = f"PMS_Signature_{n}"
    with open(src, "rb") as f:
        try:
            w = IncrementalPdfFileWriter(f, strict=False)
        except Exception as e:
            raise OperationError("โครงสร้างไฟล์นี้ลงลายเซ็นไม่ได้ ลองส่งออกเป็น PDF ใหม่ก่อน") from e
        if box:
            tmp = out.with_name("stamp.pdf")
            tmp.write_bytes(stamp)
            style = StaticStampStyle.from_pdf_file(str(tmp), border_width=0)
        fields.append_signature_field(w, fields.SigFieldSpec(name, on_page=page_no, box=box))
        meta = signers.PdfSignatureMetadata(field_name=name, reason=p.reason or None, location=p.location or None,
                                            name=info["name"], md_algorithm="sha256", subfilter=fields.SigSeedSubFilter.PADES)
        with open(out, "wb") as o:
            signers.PdfSigner(meta, signer=signer, stamp_style=style).sign_pdf(w, output=o)
    check = signatures(out)
    if not check or not check[-1]["intact"] or not check[-1]["whole_file"]:
        out.unlink(missing_ok=True)
        raise OperationError("ลงลายเซ็นแล้วแต่ตรวจสอบไม่ผ่าน จึงไม่ได้สร้างไฟล์")
    return {"certificate": info, "warnings": warnings}


@lru_cache(maxsize=1)
def _roots():
    """Certificate authorities this computer trusts. Read locally; nothing is fetched."""
    from asn1crypto import x509

    ders = []
    if sys.platform == "win32":
        ders = [c for c, enc, _ in ssl.enum_certificates("ROOT") if enc == "x509_asn"]
    else:
        ders = ssl.create_default_context().get_ca_certs(binary_form=True)
    out = []
    for der in ders:
        try:
            c = x509.Certificate.load(der)
            c.native  # noqa: B018  (parses everything now, so a broken entry cannot fail later)
            out.append(c)
        except Exception:
            continue
    return out


def signatures(path: Path) -> list[dict]:
    """State of every signature in the file, oldest first. Never uses the network."""
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko.sign.validation.status import SignatureCoverageLevel
    from pyhanko_certvalidator import ValidationContext

    out = []
    with open(path, "rb") as f:
        try:
            sigs = list(PdfFileReader(io.BytesIO(f.read()), strict=False).embedded_regular_signatures)
        except Exception as e:
            raise OperationError("อ่านลายเซ็นในไฟล์นี้ไม่ได้") from e
    for s in sigs:
        r = {"field": s.field_name, "name": "", "issuer": "", "self_signed": False, "time": None, "intact": False,
             "whole_file": False, "trusted": False, "reason": "", "location": "", "valid_to": None}
        try:
            r |= _cert_info(s.signer_cert)
            r["reason"], r["location"] = str(s.sig_object.get("/Reason", "")), str(s.sig_object.get("/Location", ""))
            t = s.self_reported_timestamp
            r["time"] = t.isoformat() if t else None
            st = validate_pdf_signature(s, ValidationContext(trust_roots=_roots(), allow_fetching=False))
            r["intact"] = bool(st.intact and st.valid)
            r["whole_file"] = st.coverage == SignatureCoverageLevel.ENTIRE_FILE
            r["changed_after"] = not r["whole_file"] and not (
                st.coverage == SignatureCoverageLevel.ENTIRE_REVISION and st.docmdp_ok)
            r["trusted"] = bool(st.trusted)
        except Exception:
            logging.getLogger("pms.signing").warning("a signature could not be checked", exc_info=True)
        out.append(r)
    return out


def self_signed(name: str, organization: str, password: str, years: int = 3) -> bytes:
    """A certificate for internal use or trials; nobody else vouches for it."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]
                    + ([x509.NameAttribute(NameOID.ORGANIZATION_NAME, organization)] if organization else []))
    now = dt.datetime.now(dt.timezone.utc)
    usage = dict.fromkeys(("key_encipherment", "data_encipherment", "key_agreement", "key_cert_sign", "crl_sign",
                           "encipher_only", "decipher_only"), False)
    cert = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=365 * years))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, **usage), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    return pkcs12.serialize_key_and_certificates(name.encode("utf-8"), key, cert, None,
                                                 serialization.BestAvailableEncryption(password.encode("utf-8")))

"""Client-ready single-experiment PDF export with lazy library loading.

ReportLab, pypdf, and Pillow are deliberately imported ONLY inside
generate_experiment_pdf() so the idle server keeps a minimal RAM footprint.
After export completes, temporary objects are deleted and gc.collect() runs.
"""

from __future__ import annotations

import gc
import io
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from app import config


def _fmt_num(val: Any, decimals: int = 2) -> str:
    if val is None or val == "":
        return "—"
    try:
        num = float(val)
    except (TypeError, ValueError):
        return str(val)
    formatted = f"{num:.{decimals}f}"
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted


def _fmt_date(iso_str: str | None) -> str:
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return iso_str


def _fmt_date_short(iso_str: str | None) -> str:
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return iso_str[:10]


def _text_html(text: str | None) -> str:
    if not text or not text.strip():
        return "<i>Not recorded.</i>"
    return escape(text.strip()).replace("\n", "<br/>")


def _appendix_letter(index: int) -> str:
    """Convert 0-based index to Excel-style letter (A, B, ..., Z, AA, AB)."""
    result = ""
    n = index
    while True:
        result = chr(ord("A") + (n % 26)) + result
        n = n // 26 - 1
        if n < 0:
            break
    return result


def generate_experiment_pdf(
    experiment: dict[str, Any],
    reagents: list[dict[str, Any]],
    tlc: dict[str, Any] | None,
    inventory: dict[str, Any],
    attachments: list[dict[str, Any]],
) -> tuple[Path, str]:
    """Build and merge a branded client-ready PDF for a single experiment.

    Saves the output under exports/<PROJECT_CODE>/<EXP_CODE>_<timestamp>.pdf
    and returns (output_path, filename).
    """
    # Lazy imports to keep idle RAM ~30-60 MB
    from PIL import Image as PILImage
    from pypdf import PdfReader, PdfWriter
    from reportlab.graphics.shapes import Circle, Drawing, Line, Rect, String
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm, mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import (
        Image as RLImage,
        KeepTogether,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    NAVY = colors.HexColor("#173B1E")       # NaturaLyn deep forest green
    TEAL = colors.HexColor("#4B991C")       # NaturaLyn vibrant botanical green
    TEAL_LIGHT = colors.HexColor("#ECF5E6") # Soft sage tint
    LIMIT_BG = colors.HexColor("#FEF3C7")
    LIMIT_TEXT = colors.HexColor("#92400E")
    SLATE = colors.HexColor("#1F2F22")
    MUTED = colors.HexColor("#5B6E5E")
    BORDER = colors.HexColor("#CBD8C9")
    BG_SOFT = colors.HexColor("#F5F9F3")
    GREEN_BG = colors.HexColor("#DCFCE7")
    GREEN_TEXT = colors.HexColor("#166534")
    AMBER_BG = colors.HexColor("#FEF3C7")
    AMBER_TEXT = colors.HexColor("#92400E")
    RED_BG = colors.HexColor("#FEE2E2")
    RED_TEXT = colors.HexColor("#991B1B")

    page_w, page_h = A4
    margin_x = 1.6 * cm
    usable_w = page_w - 2 * margin_x

    exp_code = experiment["exp_code"]
    project_code = experiment["project_code"]
    export_dir = config.get_project_export_dir(project_code)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{config.safe_segment(exp_code)}_{ts}.pdf"
    out_path = export_dir / filename

    styles = getSampleStyleSheet()
    s_title = ParagraphStyle(
        "DocTitle", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=15, leading=18, textColor=colors.white,
    )
    s_subtitle = ParagraphStyle(
        "DocSubtitle", parent=styles["Normal"], fontName="Helvetica",
        fontSize=8.5, leading=11, textColor=colors.HexColor("#CBD5E1"),
    )
    s_code = ParagraphStyle(
        "DocCode", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=13, leading=16, textColor=colors.white, alignment=TA_RIGHT,
    )
    s_section = ParagraphStyle(
        "SectionHead", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=10.5, leading=13, textColor=NAVY, spaceBefore=8, spaceAfter=4,
    )
    s_body = ParagraphStyle(
        "Body", parent=styles["Normal"], fontName="Helvetica",
        fontSize=8.5, leading=12, textColor=SLATE,
    )
    s_body_sm = ParagraphStyle(
        "BodySm", parent=styles["Normal"], fontName="Helvetica",
        fontSize=7.8, leading=10.5, textColor=SLATE,
    )
    s_label = ParagraphStyle(
        "Label", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=7.8, leading=10, textColor=MUTED,
    )
    s_th = ParagraphStyle(
        "TH", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=7.5, leading=9.5, textColor=colors.white, alignment=TA_LEFT,
    )
    s_th_c = ParagraphStyle("THC", parent=s_th, alignment=TA_CENTER)
    s_td = ParagraphStyle(
        "TD", parent=styles["Normal"], fontName="Helvetica",
        fontSize=7.5, leading=9.5, textColor=SLATE,
    )
    s_td_c = ParagraphStyle("TDC", parent=s_td, alignment=TA_CENTER)
    s_td_bold = ParagraphStyle(
        "TDB", parent=s_td, fontName="Helvetica-Bold", textColor=LIMIT_TEXT,
    )
    s_badge = ParagraphStyle(
        "Badge", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=8, leading=10, textColor=GREEN_TEXT, alignment=TA_CENTER,
    )

    def _fit_image_flowable(img_path: Path, max_w: float, max_h: float) -> Any | None:
        if not img_path or not img_path.exists():
            return None
        try:
            suffix = img_path.suffix.lower()
            if suffix == ".svg":
                return None  # Handled gracefully with fallback notice
            with PILImage.open(img_path) as im:
                if im.mode in ("RGBA", "LA", "P"):
                    bg = PILImage.new("RGB", im.size, (255, 255, 255))
                    rgba = im.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[-1])
                    im_rgb = bg
                else:
                    im_rgb = im.convert("RGB")
                # Cap resolution to avoid bloating client PDFs
                if im_rgb.width > 1800 or im_rgb.height > 1800:
                    im_rgb.thumbnail((1800, 1800), PILImage.LANCZOS)
                buf = io.BytesIO()
                im_rgb.save(buf, format="PNG", optimize=True)
                buf.seek(0)
                iw, ih = im_rgb.size
                scale = min(max_w / iw, max_h / ih, 1.0)
                return RLImage(buf, width=iw * scale, height=ih * scale)
        except Exception:
            return None

    def _normalize_tlc_spots(raw_spots_val: Any) -> tuple[list[str], list[dict[str, Any]]]:
        """Return (lanes, spots_with_auto_co) supporting SM/Co/RM or SM1/SM2/Co/RM."""
        raw: list[dict[str, Any]] = []
        if isinstance(raw_spots_val, str):
            try:
                raw = json.loads(raw_spots_val)
            except json.JSONDecodeError:
                raw = []
        elif isinstance(raw_spots_val, list):
            raw = list(raw_spots_val)

        # Normalize legacy lane names gracefully
        source_spots: list[dict[str, Any]] = []
        has_two_sm = False
        for sp in raw:
            lane = str(sp.get("lane", "RM"))
            if lane == "Product":
                lane = "RM"
            if lane in ("Co", "Co-spot"):
                continue  # Co-spot is always auto-derived from SM(s) + RM
            if lane in ("SM1", "SM2"):
                has_two_sm = True
            if lane not in ("SM", "SM1", "SM2", "RM"):
                continue
            try:
                rf = max(0.0, min(1.0, float(sp.get("rf", 0.5))))
            except (TypeError, ValueError):
                continue
            source_spots.append({
                "lane": lane,
                "rf": round(rf, 2),
                "intensity": sp.get("intensity", "major"),
                "color": sp.get("color") or "#1e293b",
                "label": sp.get("label") or "",
            })

        # Also check if stoichiometry has >= 2 starting materials
        sm_count = sum(1 for r in reagents if "sm" in (r.get("role") or "").lower() or "substrate" in (r.get("role") or "").lower())
        if sm_count >= 2:
            has_two_sm = True

        if has_two_sm:
            lanes = ["SM1", "SM2", "Co", "RM"]
            for sp in source_spots:
                if sp["lane"] == "SM":
                    sp["lane"] = "SM1"
        else:
            lanes = ["SM", "Co", "RM"]

        # Auto-mirror every SM(s) and RM spot onto Co at the exact same Rf
        co_keys: set[tuple[float, str, str]] = set()
        co_spots: list[dict[str, Any]] = []
        for sp in source_spots:
            key = (sp["rf"], sp["intensity"], sp["color"])
            if key in co_keys:
                continue
            co_keys.add(key)
            co_spots.append({
                "lane": "Co",
                "rf": sp["rf"],
                "intensity": sp["intensity"],
                "color": sp["color"],
                "label": sp["label"] or f"from {sp['lane']}",
            })

        return lanes, source_spots + co_spots

    def _build_tlc_drawing(tlc_data: dict[str, Any]) -> Any:
        # Strict 2.5 height : 1 width compact silica plate rectangle
        lanes, spots = _normalize_tlc_spots(tlc_data.get("spots_json"))
        plate_w = 44.0 if len(lanes) == 3 else 50.0
        plate_h = plate_w * 2.5
        pad_left, pad_right, pad_bottom, pad_top = 22.0, 10.0, 14.0, 8.0
        d_w = pad_left + plate_w + pad_right
        d_h = pad_bottom + plate_h + pad_top
        plate_x, plate_y = pad_left, pad_bottom

        d = Drawing(d_w, d_h)
        d.add(Rect(plate_x, plate_y, plate_w, plate_h, fillColor=colors.HexColor("#F8FBF6"), strokeColor=NAVY, strokeWidth=1.0))
        base_y = plate_y + plate_h * 0.10
        front_y = plate_y + plate_h * 0.90

        d.add(Line(plate_x, base_y, plate_x + plate_w, base_y, strokeColor=MUTED, strokeWidth=0.6, strokeDashArray=[2, 2]))
        d.add(Line(plate_x, front_y, plate_x + plate_w, front_y, strokeColor=TEAL, strokeWidth=0.7, strokeDashArray=[2.5, 2]))
        d.add(String(plate_x - 3, base_y - 2, "0.0", fontSize=5.2, fillColor=MUTED, textAnchor="end"))
        d.add(String(plate_x - 3, front_y - 2, "1.0", fontSize=5.2, fillColor=TEAL, textAnchor="end"))

        lane_x = {}
        for i, name in enumerate(lanes):
            cx = plate_x + (plate_w / len(lanes)) * (i + 0.5)
            lane_x[name] = cx
            d.add(String(cx, plate_y - 9, name, fontSize=5.8, fillColor=NAVY, textAnchor="middle", fontName="Helvetica-Bold"))

        for sp in spots:
            lane = sp["lane"]
            if lane not in lane_x:
                continue
            cx = lane_x[lane]
            cy = base_y + sp["rf"] * (front_y - base_y)
            intensity = sp["intensity"]
            try:
                c = colors.HexColor(sp["color"])
            except Exception:
                c = colors.HexColor("#1e293b")
            r_maj = 3.8 if len(lanes) == 3 else 3.3
            if intensity == "major":
                d.add(Circle(cx, cy, r_maj, fillColor=c, strokeColor=NAVY, strokeWidth=0.45))
            elif intensity == "minor":
                d.add(Circle(cx, cy, r_maj * 0.68, fillColor=c, strokeColor=NAVY, strokeWidth=0.35))
            elif intensity == "faint":
                d.add(Circle(cx, cy, r_maj * 0.65, fillColor=colors.HexColor("#E2E8F0"), strokeColor=MUTED, strokeWidth=0.45, strokeDashArray=[1.2, 1.2]))
            elif intensity == "streak":
                d.add(Rect(cx - 2.1, cy - 8, 4.2, 16, rx=2, ry=2, fillColor=c, strokeColor=NAVY, strokeWidth=0.3))
        return d

    def _section_header(title: str) -> Table:
        t = Table([[Paragraph(title, s_section)]], colWidths=[usable_w])
        t.setStyle(TableStyle([
            ("LINEBELOW", (0, 0), (-1, -1), 1.0, TEAL),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        return t

    def _draw_page_chrome(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        # Subtle footer line & metadata
        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.5)
        canvas.line(margin_x, 1.25 * cm, page_w - margin_x, 1.25 * cm)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(
            margin_x, 0.85 * cm,
            f"{config.APP_BRAND}  |  {config.APP_TAGLINE}  |  {exp_code}  |  Created by: {experiment.get('author_name', '')}",
        )
        canvas.drawRightString(
            page_w - margin_x, 0.85 * cm,
            f"Page {doc.page}  |  Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        )
        canvas.restoreState()

    story: list[Any] = []

    # 1. Branded Header Banner with NaturaLyn Labs Logo
    client_str = experiment.get("project_client") or "Internal"
    logo_path = config.STATIC_DIR / "img" / "naturalyn-logo.png"
    logo_flow = _fit_image_flowable(logo_path, 4.4 * cm, 1.8 * cm) if logo_path.exists() else None
    header_left_items: list[Any] = []
    if logo_flow:
        logo_card = Table([[logo_flow]], colWidths=[4.8 * cm])
        logo_card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("ROUNDEDCORNERS", [6, 6, 6, 6]),
        ]))
        header_left_items.append(logo_card)
        header_left_items.append(Spacer(1, 5))
    header_left_items.append(Paragraph(f"{escape(experiment.get('project_name', ''))}", s_title))
    header_left_items.append(Spacer(1, 2))
    header_left_items.append(
        Paragraph(
            f"Client: {escape(client_str)} &nbsp;&bull;&nbsp; Project Code: {escape(project_code)}",
            s_subtitle,
        )
    )
    header_left = header_left_items
    header_right = [
        Paragraph(escape(exp_code), s_code),
        Spacer(1, 2),
        Paragraph(
            f"Status: {escape(experiment.get('status', 'In Progress'))}",
            ParagraphStyle("HS", parent=s_subtitle, alignment=TA_RIGHT),
        ),
    ]
    banner = Table([[header_left, header_right]], colWidths=[usable_w * 0.62, usable_w * 0.38])
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LINEBELOW", (0, 0), (-1, -1), 3, TEAL),
    ]))
    story.append(banner)

    # Authorship + QC Badge Strip
    qc_status = experiment.get("qc_status") or "Pending Review"
    if qc_status == "Approved":
        qc_bg, qc_fg = GREEN_BG, GREEN_TEXT
    elif qc_status == "Needs Revision":
        qc_bg, qc_fg = RED_BG, RED_TEXT
    else:
        qc_bg, qc_fg = AMBER_BG, AMBER_TEXT

    created_badge_text = (
        f"<b>Created by:</b> {escape(experiment.get('author_name', 'Unknown'))} "
        f"({escape(experiment.get('author_initials', ''))}) &nbsp;|&nbsp; "
        f"<b>Date:</b> {_fmt_date_short(experiment.get('created_at'))}"
    )
    era_level = (experiment.get("era_level") or "LOW").upper()
    if era_level == "HIGH":
        era_bg, era_fg = RED_BG, RED_TEXT
        era_badge_text = "ERA: HIGH RISK"
    else:
        era_bg, era_fg = GREEN_BG, GREEN_TEXT
        era_badge_text = "ERA: LOW"

    qc_badge_text = f"QC: {escape(qc_status)}"
    if experiment.get("qc_reviewer_name") and qc_status != "Pending Review":
        qc_badge_text += f" by {escape(experiment['qc_reviewer_name'])} ({_fmt_date_short(experiment.get('qc_reviewed_at'))})"

    meta_strip = Table(
        [[
            Paragraph(created_badge_text, s_body_sm),
            Paragraph(era_badge_text, ParagraphStyle("ERAB", parent=s_badge, textColor=era_fg, fontSize=7.4)),
            Paragraph(qc_badge_text, ParagraphStyle("QCB", parent=s_badge, textColor=qc_fg, fontSize=7.4)),
        ]],
        colWidths=[usable_w * 0.50, usable_w * 0.18, usable_w * 0.32],
    )
    meta_strip.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), BG_SOFT),
        ("BACKGROUND", (1, 0), (1, 0), era_bg),
        ("BACKGROUND", (2, 0), (2, 0), qc_bg),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(meta_strip)

    if experiment.get("era_notes") and experiment["era_notes"].strip():
        era_note_bg = RED_BG if era_level == "HIGH" else BG_SOFT
        era_note_fg = "#991B1B" if era_level == "HIGH" else "#5B6E5E"
        era_note_tbl = Table(
            [[Paragraph(f"<font color='{era_note_fg}' size='7.2'><b>ERA Safety Notes:</b> {escape(experiment['era_notes'].strip())}</font>", s_body_sm)]],
            colWidths=[usable_w],
        )
        era_note_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), era_note_bg),
            ("BOX", (0, 0), (-1, -1), 0.4, BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(era_note_tbl)

    if experiment.get("title"):
        story.append(Spacer(1, 5))
        story.append(Paragraph(f"<b>Title:</b> {escape(experiment['title'])}", s_body))

    # 2. Reaction Scheme (kept together as one block)
    sec1_block: list[Any] = [_section_header("1. Reaction Scheme")]
    scheme_path = config.resolve_data_relpath(experiment.get("scheme_img_path"))
    scheme_flow = _fit_image_flowable(scheme_path, usable_w - 16, 6.8 * cm) if scheme_path else None
    if scheme_flow:
        scheme_box = Table([[scheme_flow]], colWidths=[usable_w])
        scheme_box.setStyle(TableStyle([
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        sec1_block.append(scheme_box)
    else:
        note_txt = "<i>No scheme image attached.</i>"
        if scheme_path and scheme_path.suffix.lower() == ".svg":
            note_txt = "<i>SVG reaction scheme stored in archive (paste raster PNG from ChemDraw for PDF embedding).</i>"
        sec1_block.append(Paragraph(note_txt, s_body_sm))
    if experiment.get("scheme_cdxml_path"):
        cd_name = Path(experiment["scheme_cdxml_path"]).name
        sec1_block.append(Spacer(1, 2))
        sec1_block.append(Paragraph(f"<font color='#5B6E5E' size='7'>Editable ChemDraw file on archive: {escape(cd_name)}</font>", s_body_sm))
    story.append(KeepTogether(sec1_block))

    # 3. Stoichiometry Table (kept together with header)
    sec2_head = _section_header("2. Stoichiometry & Calculation Table")
    st_headers = [
        Paragraph("Chemical Name", s_th),
        Paragraph("Role", s_th),
        Paragraph("Qty", s_th_c),
        Paragraph("Unit", s_th_c),
        Paragraph("Density", s_th_c),
        Paragraph("MW", s_th_c),
        Paragraph("mmol", s_th_c),
        Paragraph("eq / V", s_th_c),
        Paragraph("Source", s_th),
    ]
    st_rows = [st_headers]
    st_styles: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if reagents:
        for idx, r in enumerate(reagents, start=1):
            is_lim = bool(r.get("is_limiting"))
            is_solv = (r.get("role") or "").strip().lower() == "solvent"
            mode = r.get("calc_mode") or "mw"
            conc = r.get("conc_value")
            name_txt = escape(r.get("chemical_name") or "—")
            if is_lim:
                name_txt += " <font color='#92400E'><b>[LR]</b></font>"
            src_txt = escape(r.get("source_exp_code") or r.get("source_text") or "Commercial")
            row_style = s_td_bold if is_lim else s_td
            row_c_style = ParagraphStyle("LRc", parent=row_style, alignment=TA_CENTER) if is_lim else s_td_c

            if is_solv:
                dens_txt, mw_txt, mmol_txt = "—", "—", "—"
                eq_txt = f"{_fmt_num(r.get('eq'), 2)} V" if r.get("eq") is not None else "—"
            elif mode == "catalyst_wt":
                dens_txt, mw_txt, mmol_txt = "—", "—", "—"
                eq_txt = f"{_fmt_num(conc, 2)}% w/w" if conc is not None else "—"
            elif mode == "molarity":
                dens_txt = "—"
                mw_txt = f"{_fmt_num(conc, 2)} M" if conc is not None else "—"
                mmol_txt = _fmt_num(r.get("mmol"), 3)
                eq_txt = _fmt_num(r.get("eq"), 2)
            elif mode == "wt_pct":
                dens_txt = _fmt_num(r.get("density"), 3)
                mw_txt = f"{_fmt_num(r.get('mw'), 2)} ({_fmt_num(conc, 1)}%)" if conc is not None else _fmt_num(r.get("mw"), 2)
                mmol_txt = _fmt_num(r.get("mmol"), 3)
                eq_txt = _fmt_num(r.get("eq"), 2)
            else:
                dens_txt = _fmt_num(r.get("density"), 3)
                mw_txt = _fmt_num(r.get("mw"), 2)
                mmol_txt = _fmt_num(r.get("mmol"), 3)
                eq_txt = _fmt_num(r.get("eq"), 2)

            st_rows.append([
                Paragraph(name_txt, row_style),
                Paragraph(escape(r.get("role") or "—"), s_td),
                Paragraph(_fmt_num(r.get("qty_value"), 3), row_c_style),
                Paragraph(escape(r.get("qty_unit") or "—"), s_td_c),
                Paragraph(dens_txt, s_td_c),
                Paragraph(mw_txt, s_td_c),
                Paragraph(mmol_txt, s_td_c),
                Paragraph(eq_txt, row_c_style),
                Paragraph(src_txt, s_td),
            ])
            if is_lim:
                st_styles.append(("BACKGROUND", (0, idx), (-1, idx), LIMIT_BG))
            elif idx % 2 == 0:
                st_styles.append(("BACKGROUND", (0, idx), (-1, idx), BG_SOFT))
    else:
        st_rows.append([Paragraph("<i>No reagents recorded.</i>", s_body_sm)] + [""] * 8)
        st_styles.append(("SPAN", (0, 1), (-1, 1)))

    col_w = [
        usable_w * 0.24, usable_w * 0.11, usable_w * 0.08, usable_w * 0.06,
        usable_w * 0.08, usable_w * 0.08, usable_w * 0.09, usable_w * 0.07,
        usable_w * 0.19,
    ]
    st_table = Table(st_rows, colWidths=col_w, repeatRows=1)
    st_table.setStyle(TableStyle(st_styles))
    story.append(KeepTogether([sec2_head, st_table]))

    # 4. Procedure (kept together with header)
    story.append(KeepTogether([
        _section_header("3. Experimental Procedure"),
        Paragraph(_text_html(experiment.get("procedure")), s_body),
    ]))

    # 5. TLC Section (Compact 2.5:1 vertical plate | Solvent/Vis/Notes | slim Rf table | optional photo)
    if tlc:
        tlc_lanes, tlc_spots = _normalize_tlc_spots(tlc.get("spots_json"))
        tlc_block: list[Any] = [_section_header("4. Thin-Layer Chromatography (TLC)")]

        # Compact vector plate guarantees razor-sharp 2.5:1 ratio and tiny PDF footprint
        plate_flow = _build_tlc_drawing(tlc)

        # Compact Rf table: Lane | Rf | Note (Type column removed)
        rf_rows = [[
            Paragraph("Lane", s_th_c),
            Paragraph("R<sub>f</sub>", s_th_c),
            Paragraph("Note", s_th),
        ]]
        source_only_spots = [s for s in tlc_spots if s["lane"] != "Co"]
        if source_only_spots:
            for sp in sorted(source_only_spots, key=lambda x: (tlc_lanes.index(x["lane"]) if x["lane"] in tlc_lanes else 9, -float(x.get("rf", 0)))):
                rf_rows.append([
                    Paragraph(escape(str(sp.get("lane", ""))), s_td_c),
                    Paragraph(f"{float(sp.get('rf', 0)):.2f}", s_td_c),
                    Paragraph(escape(str(sp.get("label") or "—")), s_td),
                ])
        else:
            rf_rows.append([Paragraph("<i>No spots recorded.</i>", s_body_sm), "", ""])

        photo_path = config.resolve_data_relpath(tlc.get("photo_path"))
        photo_flow = _fit_image_flowable(photo_path, 3.6 * cm, 4.6 * cm) if photo_path else None

        if photo_flow:
            plate_col_w = 2.7 * cm
            photo_col_w = 3.9 * cm
            rf_col_w = 4.6 * cm
            meta_col_w = usable_w - plate_col_w - rf_col_w - photo_col_w
        else:
            plate_col_w = 2.9 * cm
            rf_col_w = 5.2 * cm
            meta_col_w = usable_w - plate_col_w - rf_col_w

        rf_inner_w = rf_col_w - 8
        rf_tbl = Table(rf_rows, colWidths=[rf_inner_w * 0.25, rf_inner_w * 0.21, rf_inner_w * 0.54])
        rf_style: list[tuple[Any, ...]] = [
            ("BACKGROUND", (0, 0), (-1, 0), TEAL),
            ("BOX", (0, 0), (-1, -1), 0.35, BORDER),
            ("INNERGRID", (0, 0), (-1, -1), 0.25, BORDER),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]
        if not source_only_spots:
            rf_style.append(("SPAN", (0, 1), (-1, 1)))
        rf_tbl.setStyle(TableStyle(rf_style))

        # Dedicated Solvent System, Visualization, and TLC Notes panel
        meta_inner_w = meta_col_w - 8
        meta_rows = [
            [Paragraph("Solvent System", s_label), Paragraph(_text_html(tlc.get("solvent_system")), s_body_sm)],
            [Paragraph("Visualization", s_label), Paragraph(_text_html(tlc.get("visualization")), s_body_sm)],
            [Paragraph("TLC Notes", s_label), Paragraph(_text_html(tlc.get("notes")), s_body_sm)],
        ]
        meta_tbl = Table(meta_rows, colWidths=[meta_inner_w * 0.32, meta_inner_w * 0.68])
        meta_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOX", (0, 0), (-1, -1), 0.35, BORDER),
            ("INNERGRID", (0, 0), (-1, -1), 0.25, BORDER),
            ("BACKGROUND", (0, 0), (0, -1), BG_SOFT),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]))

        if photo_flow:
            tlc_row_tbl = Table(
                [
                    [
                        Paragraph("<b>Plate (2.5:1)</b>", s_label),
                        Paragraph("<b>Conditions &amp; Notes</b>", s_label),
                        Paragraph("<b>R<sub>f</sub> Table</b>", s_label),
                        Paragraph("<b>TLC Photo</b>", s_label),
                    ],
                    [plate_flow, meta_tbl, rf_tbl, photo_flow],
                ],
                colWidths=[plate_col_w, meta_col_w, rf_col_w, photo_col_w],
            )
        else:
            tlc_row_tbl = Table(
                [
                    [
                        Paragraph("<b>Plate (2.5:1)</b>", s_label),
                        Paragraph("<b>Conditions &amp; Notes</b>", s_label),
                        Paragraph("<b>R<sub>f</sub> Table</b>", s_label),
                    ],
                    [plate_flow, meta_tbl, rf_tbl],
                ],
                colWidths=[plate_col_w, meta_col_w, rf_col_w],
            )

        tlc_styles: list[tuple[Any, ...]] = [
            ("BACKGROUND", (0, 0), (-1, 0), BG_SOFT),
            ("BOX", (0, 0), (-1, -1), 0.45, BORDER),
            ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER),
            ("ALIGN", (0, 0), (0, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("VALIGN", (0, 1), (0, 1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]
        if photo_flow:
            tlc_styles.append(("ALIGN", (3, 0), (3, -1), "CENTER"))
            tlc_styles.append(("VALIGN", (3, 1), (3, 1), "MIDDLE"))
        tlc_row_tbl.setStyle(TableStyle(tlc_styles))

        tlc_block.append(tlc_row_tbl)
        story.append(KeepTogether(tlc_block))

    # 6. Observation, Workup, Purification & Output (NEVER split mid-section!)
    sec5_block: list[Any] = [_section_header("5. Observation, Workup, Purification & Output")]
    owp_rows = [
        [Paragraph("Observation", s_label), Paragraph(_text_html(experiment.get("observation")), s_body_sm)],
        [Paragraph("Workup", s_label), Paragraph(_text_html(experiment.get("workup")), s_body_sm)],
        [Paragraph("Purification", s_label), Paragraph(_text_html(experiment.get("purification")), s_body_sm)],
    ]
    owp_tbl = Table(owp_rows, colWidths=[usable_w * 0.2, usable_w * 0.8])
    owp_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("BACKGROUND", (0, 0), (0, -1), BG_SOFT),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    sec5_block.append(owp_tbl)
    sec5_block.append(Spacer(1, 5))

    # Output & Yield Summary Card + Inventory Ledger
    out_qty_str = f"{_fmt_num(experiment.get('output_qty_g'), 4)} g" if experiment.get("output_qty_g") is not None else "—"
    yield_str = f"{_fmt_num(experiment.get('output_yield_pct'), 1)}%" if experiment.get("output_yield_pct") is not None else "—"
    out_table = Table(
        [
            [
                Paragraph("<b>Output Product</b>", s_label),
                Paragraph("<b>Output MW</b>", s_label),
                Paragraph("<b>Isolated Quantity</b>", s_label),
                Paragraph("<b>% Yield</b>", s_label),
            ],
            [
                Paragraph(escape(experiment.get("output_name") or "—"), s_body),
                Paragraph(_fmt_num(experiment.get("output_mw"), 2), s_body),
                Paragraph(out_qty_str, s_body),
                Paragraph(f"<b><font color='#4B991C'>{yield_str}</font></b>", s_body),
            ],
        ],
        colWidths=[usable_w * 0.42, usable_w * 0.16, usable_w * 0.22, usable_w * 0.20],
    )
    out_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), TEAL_LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.6, TEAL),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    sec5_block.append(out_table)

    if inventory:
        usage_details = ""
        if inventory.get("usages"):
            parts = [f"{_fmt_num(u['used_qty_g'], 4)} g in {escape(u['target_exp_code'])}" for u in inventory["usages"]]
            usage_details = f" ({'; '.join(parts)})"
        ledger_txt = (
            f"<b>Inventory Ledger:</b> Isolated: {_fmt_num(inventory.get('isolated_qty_g'), 4)} g &nbsp;|&nbsp; "
            f"Used: {_fmt_num(inventory.get('used_qty_g'), 4)} g{usage_details} &nbsp;|&nbsp; "
            f"<b>Remaining: {_fmt_num(inventory.get('remaining_qty_g'), 4)} g</b>"
        )
        ledger_box = Table([[Paragraph(ledger_txt, s_body_sm)]], colWidths=[usable_w])
        ledger_box.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), BG_SOFT),
            ("BOX", (0, 0), (-1, -1), 0.4, BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        sec5_block.append(ledger_box)
    story.append(KeepTogether(sec5_block))

    # 7. Analytical Data & Conclusion (kept together as one block)
    sec6_block: list[Any] = [_section_header("6. Analytical Characterization & Conclusion")]
    an_rows = [
        [Paragraph("<sup>1</sup>H NMR", s_label), Paragraph(_text_html(experiment.get("nmr_1h")), s_body_sm)],
        [Paragraph("<sup>13</sup>C NMR", s_label), Paragraph(_text_html(experiment.get("nmr_13c")), s_body_sm)],
        [Paragraph("LCMS / HRMS", s_label), Paragraph(_text_html(experiment.get("lcms")), s_body_sm)],
        [Paragraph("MP / BP", s_label), Paragraph(_text_html(experiment.get("mp_bp")), s_body_sm)],
        [Paragraph("IR Notes", s_label), Paragraph(_text_html(experiment.get("ir_notes")), s_body_sm)],
        [Paragraph("Conclusion", s_label), Paragraph(_text_html(experiment.get("conclusion")), s_body_sm)],
    ]
    an_tbl = Table(an_rows, colWidths=[usable_w * 0.2, usable_w * 0.8])
    an_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("BACKGROUND", (0, 0), (0, -1), BG_SOFT),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    sec6_block.append(an_tbl)
    story.append(KeepTogether(sec6_block))

    # 8. Included Appendices Index + 9. Signature & QC Sign-Off Footer
    included_atts = [a for a in attachments if a.get("include_in_pdf")]
    signoff_block: list[Any] = []
    if included_atts:
        signoff_block.append(Spacer(1, 5))
        app_list = ", ".join(
            f"Appendix {_appendix_letter(i)}: {escape(a.get('label') or Path(a['file_path']).name)}"
            for i, a in enumerate(included_atts)
        )
        signoff_block.append(Paragraph(f"<b>Attached Appendices:</b> {app_list}", s_body_sm))

    signoff_block.append(Spacer(1, 10))
    qc_block_text = f"<b>Status:</b> {escape(qc_status)}"
    if experiment.get("qc_reviewer_name"):
        qc_block_text += f"<br/><b>Reviewed by:</b> {escape(experiment['qc_reviewer_name'])}<br/><b>Date:</b> {_fmt_date(experiment.get('qc_reviewed_at'))}"
    if experiment.get("qc_comment"):
        qc_block_text += f"<br/><b>Comment:</b> {escape(experiment['qc_comment'])}"

    sig_tbl = Table(
        [
            [Paragraph("<b>Chemist / Author Sign-Off</b>", s_label), Paragraph("<b>QC Reviewer Sign-Off (Admin)</b>", s_label)],
            [
                Paragraph(
                    f"<b>Created by:</b> {escape(experiment.get('author_name', ''))} ({escape(experiment.get('author_initials', ''))})<br/>"
                    f"<b>Created:</b> {_fmt_date(experiment.get('created_at'))}<br/>"
                    f"<b>Last Updated:</b> {_fmt_date(experiment.get('updated_at'))}",
                    s_body_sm,
                ),
                Paragraph(qc_block_text, s_body_sm),
            ],
        ],
        colWidths=[usable_w * 0.5, usable_w * 0.5],
    )
    sig_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BG_SOFT),
        ("BOX", (0, 0), (-1, -1), 0.6, NAVY),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    signoff_block.append(sig_tbl)
    story.append(KeepTogether(signoff_block))

    # Render primary report into memory buffer
    main_buf = io.BytesIO()
    doc = SimpleDocTemplate(
        main_buf,
        pagesize=A4,
        leftMargin=margin_x,
        rightMargin=margin_x,
        topMargin=1.3 * cm,
        bottomMargin=1.7 * cm,
        title=f"{exp_code} — {experiment.get('project_name', '')}",
        author=experiment.get("author_name", ""),
    )
    doc.build(story, onFirstPage=_draw_page_chrome, onLaterPages=_draw_page_chrome)
    main_buf.seek(0)

    # Merge Appendices with divider pages using pypdf
    writer = PdfWriter()
    main_reader = PdfReader(main_buf)
    for page in main_reader.pages:
        writer.add_page(page)

    image_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}

    for idx, att in enumerate(included_atts):
        att_path = config.resolve_data_relpath(att.get("file_path"))
        if not att_path or not att_path.exists():
            continue
        letter = _appendix_letter(idx)
        label = att.get("label") or att_path.name
        suffix = att_path.suffix.lower()

        # Build divider page (or combined divider + embedded image for image attachments)
        div_buf = io.BytesIO()
        div_doc = SimpleDocTemplate(
            div_buf,
            pagesize=A4,
            leftMargin=margin_x,
            rightMargin=margin_x,
            topMargin=2.0 * cm,
            bottomMargin=1.8 * cm,
        )
        div_story: list[Any] = []
        div_bar = Table(
            [[Paragraph(
                f"APPENDIX {letter}",
                ParagraphStyle("AppTag", parent=s_title, fontSize=18, leading=22, alignment=TA_CENTER),
            )]],
            colWidths=[usable_w],
        )
        div_bar.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), NAVY),
            ("TOPPADDING", (0, 0), (-1, -1), 16),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 16),
            ("LINEBELOW", (0, 0), (-1, -1), 4, TEAL),
        ]))

        if suffix in image_exts:
            div_story.append(div_bar)
            div_story.append(Spacer(1, 8))
            div_story.append(Paragraph(
                f"<b>{escape(label)}</b> &nbsp;|&nbsp; <font color='#64748B'>{escape(att_path.name)} &nbsp;&bull;&nbsp; {escape(exp_code)}</font>",
                ParagraphStyle("AppSub", parent=s_body, alignment=TA_CENTER),
            ))
            div_story.append(Spacer(1, 14))
            att_img = _fit_image_flowable(att_path, usable_w, page_h - 8.5 * cm)
            if att_img:
                img_tbl = Table([[att_img]], colWidths=[usable_w])
                img_tbl.setStyle(TableStyle([
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]))
                div_story.append(img_tbl)
            div_doc.build(div_story)
            div_buf.seek(0)
            for page in PdfReader(div_buf).pages:
                writer.add_page(page)
        elif suffix == ".pdf":
            div_story.append(Spacer(1, 6.5 * cm))
            div_story.append(div_bar)
            div_story.append(Spacer(1, 16))
            div_story.append(Paragraph(
                escape(label),
                ParagraphStyle("AppTitle", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=16, leading=20, textColor=NAVY, alignment=TA_CENTER),
            ))
            div_story.append(Spacer(1, 10))
            div_story.append(Paragraph(
                f"Experiment: {escape(exp_code)} &nbsp;|&nbsp; Project: {escape(project_code)}<br/>Source File: {escape(att_path.name)}",
                ParagraphStyle("AppMeta", parent=s_body, alignment=TA_CENTER, textColor=MUTED),
            ))
            div_doc.build(div_story)
            div_buf.seek(0)
            for page in PdfReader(div_buf).pages:
                writer.add_page(page)
            try:
                att_reader = PdfReader(str(att_path))
                for page in att_reader.pages:
                    writer.add_page(page)
            except Exception as exc:
                # Never crash whole export if one attached PDF is corrupted/encrypted
                err_buf = io.BytesIO()
                err_doc = SimpleDocTemplate(err_buf, pagesize=A4)
                err_doc.build([Paragraph(f"<i>Could not merge PDF attachment '{escape(att_path.name)}': {escape(str(exc))}</i>", s_body)])
                err_buf.seek(0)
                for page in PdfReader(err_buf).pages:
                    writer.add_page(page)
        else:
            # Non-PDF/non-image file (e.g. .cdxml, .docx): include clean reference sheet
            div_story.append(Spacer(1, 6.5 * cm))
            div_story.append(div_bar)
            div_story.append(Spacer(1, 16))
            div_story.append(Paragraph(escape(label), ParagraphStyle("AppTitle2", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=15, textColor=NAVY, alignment=TA_CENTER)))
            div_story.append(Spacer(1, 10))
            div_story.append(Paragraph(
                f"Archived raw file: <b>{escape(att_path.name)}</b><br/>(Binary/raw format preserved in experiment folder; cannot render inline.)",
                ParagraphStyle("AppMeta2", parent=s_body, alignment=TA_CENTER, textColor=MUTED),
            ))
            div_doc.build(div_story)
            div_buf.seek(0)
            for page in PdfReader(div_buf).pages:
                writer.add_page(page)

    with out_path.open("wb") as f:
        writer.write(f)

    # Release heavy buffers & trigger GC to keep host RAM slim
    del writer, main_reader, main_buf, story, doc
    gc.collect()

    return out_path, filename

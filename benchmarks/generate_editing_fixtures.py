"""Generate deterministic, privacy-safe raster editing fixtures.

The fixtures contain synthetic names only. They are intended for OCR and
localized image-reconstruction tests, not for measuring OCR accuracy by
themselves. Requires Pillow and PyMuPDF (both are project dependencies).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features

try:
    import fitz
except ImportError as exc:  # pragma: no cover - dependency diagnostic
    raise SystemExit("PyMuPDF is required to wrap fixtures as image-only PDFs") from exc


FONT_CANDIDATES = [
    os.environ.get("GOTPDF_BENCHMARK_ARABIC_FONT", ""),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabicUI-Regular.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/arial.ttf",
]


def load_font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in FONT_CANDIDATES:
        if candidate and Path(candidate).is_file():
            return ImageFont.truetype(candidate, size=size)
    raise RuntimeError(
        "No Arabic-capable font found. Set GOTPDF_BENCHMARK_ARABIC_FONT "
        "to a local Arabic font file; the generator never downloads fonts."
    )


def draw_rtl(draw: ImageDraw.ImageDraw, xy, text: str, font, fill, anchor="ra"):
    kwargs = {"font": font, "fill": fill, "anchor": anchor}
    if features.check_feature("raqm"):
        kwargs.update(direction="rtl", language="ar")
    draw.text(xy, text, **kwargs)


def save_image_only_pdf(image_path: Path, pdf_path: Path):
    image = Image.open(image_path).convert("RGB")
    width, height = image.size
    pdf = fitz.open()
    page = pdf.new_page(width=595.28, height=841.89)
    page.insert_image(page.rect, stream=_image_bytes(image))
    pdf.save(pdf_path, deflate=True)
    pdf.close()


def _image_bytes(image: Image.Image) -> bytes:
    import io
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=False)
    return output.getvalue()


def make_attendance(out: Path):
    width, height = 1240, 1754
    image = Image.new("RGB", (width, height), "#ffffff")
    draw = ImageDraw.Draw(image)
    title = load_font(38)
    header = load_font(25)
    body = load_font(23)
    small = load_font(18)
    green, dark, pale = "#19734c", "#202b35", "#eef5f1"
    draw.rectangle((55, 70, width-55, 76), fill=green)
    draw_rtl(draw, (width-75, 125), "وزارة التعليم — نموذج تجريبي", header, dark)
    draw.text((75, 125), "بيانات اصطناعية للاختبار", font=small, fill="#59636d", anchor="la")
    draw_rtl(draw, (width//2, 230), "تقرير الحضور والغياب", title, green, anchor="mm")
    draw_rtl(draw, (width//2, 285), "الخميس ١٥ رجب ١٤٤٨ هـ • الصف السادس • الحصة ٣", body, "#68727b", anchor="mm")
    summary=(55,345,width-55,410)
    draw.rounded_rectangle(summary, radius=14, fill="#f0faf4", outline="#a9dfbf", width=3)
    draw_rtl(draw, (width-80,377), "حاضر: ١٢ • غائب: ٣ • متأخر: ١", body, dark, anchor="rm")
    # RTL table columns: number, name, status. Each target cell is recorded.
    x0, x1, x2, x3 = 55, 130, 875, width-55
    y=455; row_h=58
    draw.rectangle((x0,y,x3,y+row_h),fill="#e8ecef")
    draw_rtl(draw, (x3-18,y+row_h//2), "اسم الطالب", header, dark, anchor="rm")
    draw.text((x1-15,y+row_h//2),"م",font=header,fill=dark,anchor="rm")
    draw_rtl(draw, (x0+22,y+row_h//2), "الحالة", header, dark, anchor="lm")
    names=[
      "طالب تجريبي واحد","طالب تجريبي اثنان","طالب تجريبي ثلاثة","طالب تجريبي أربعة",
      "طالب تجريبي خمسة","طالب تجريبي ستة","طالب تجريبي سبعة","طالب تجريبي ثمانية",
      "طالب تجريبي تسعة","طالب تجريبي عشرة","طالب تجريبي أحد عشر","طالب تجريبي اثنا عشر",
      "طالب تجريبي ثلاثة عشر","طالب تجريبي أربعة عشر","طالب تجريبي خمسة عشر","طالب تجريبي ستة عشر",
    ]
    statuses=["حاضر","غائب","حاضر","بعذر","حاضر","حاضر","متأخر","حاضر","غائب","حاضر","حاضر","حاضر","بعذر","حاضر","حاضر","حاضر"]
    targets=[]
    for i,(name,status) in enumerate(zip(names,statuses),1):
        top=y+row_h*i
        fill="#ffffff" if i%2 else "#f6f8f9"
        draw.rectangle((x0,top,x3,top+row_h),fill=fill)
        draw.line((x0,top+row_h,x3,top+row_h),fill="#d9dfe3",width=1)
        draw_rtl(draw, (x3-18,top+row_h//2), name, body, dark, anchor="rm")
        draw.text((x1-15,top+row_h//2),str(i),font=small,fill="#6a737b",anchor="rm")
        color={"حاضر":"#d8f4e2","غائب":"#f9dddd","بعذر":"#dce9fb","متأخر":"#fff0c9"}[status]
        pill=(x0+12,top+10,x1-12,top+row_h-10)
        draw.rounded_rectangle(pill,radius=18,fill=color)
        draw_rtl(draw, ((pill[0]+pill[2])//2,(pill[1]+pill[3])//2), status, small, dark, anchor="mm")
        if i==4:
            # Ground-truth boxes use image pixel coordinates and identify a synthetic target only.
            targets.append({"id":"attendance-name-row-04","kind":"raster_text","text":name,"bbox":[x2,top,x3,top+row_h],"language":"ar","direction":"rtl","protected_regions":["neighbor_rows","status_pill","table_rules"]})
        if i==7:
            targets.append({"id":"attendance-status-row-07","kind":"raster_text","text":status,"bbox":[x0,top,x1,top+row_h],"language":"ar","direction":"rtl","protected_regions":["student_name","neighbor_rows"]})
    draw_rtl(draw, (width-80, y+row_h*18+65), "المعلم: اسم تجريبي", body, dark)
    draw.text((80, y+row_h*18+65),"مدير المدرسة: اسم تجريبي",font=body,fill=dark,anchor="la")
    image_path=out/"synthetic_attendance_ar.png"
    image.save(image_path,optimize=False)
    pdf_path=out/"synthetic_attendance_ar_image_only.pdf"
    save_image_only_pdf(image_path,pdf_path)
    return {"id":"synthetic-attendance-ar","image":image_path.name,"pdf":pdf_path.name,"source_type":"raster_only_pdf","page_size_px":[width,height],"targets":targets,"privacy":"synthetic_names_only"}


def make_poster(out: Path):
    width,height=1240,1754
    image=Image.new("RGB",(width,height),"#f5fbfc")
    draw=ImageDraw.Draw(image)
    title=load_font(58); subtitle=load_font(32); body=load_font(28); small=load_font(19)
    draw.rectangle((0,0,width,28),fill="#087f83")
    draw.rounded_rectangle((75,190,width-75,350),radius=55,fill="#ffffff",outline="#12a6a0",width=5)
    draw_rtl(draw, (width//2,270), "جدول اللقاءات عن بُعد", title, "#29123d", anchor="mm")
    draw_rtl(draw, (width//2,430), "لقاءات المعلمين والمعلمات — نموذج تجريبي", subtitle, "#ffffff", anchor="mm")
    draw.rounded_rectangle((75,390,width-75,480),radius=35,fill="#174b82")
    draw_rtl(draw, (width//2,590), "الخميس ١٥ / ٧ / ١٤٤٨ هـ", title, "#29123d", anchor="mm")
    rows=[("اللقاء الأول","من ٨:٠٠ إلى ٩:٠٠ صباحًا"),("اللقاء الثاني","من ٩:٠٠ إلى ١٠:٠٠ صباحًا")]
    targets=[]
    for i,(label,time) in enumerate(rows):
        top=720+i*260
        draw.rounded_rectangle((70,top,width-70,top+205),radius=28,fill="#ffffff",outline="#1aa9a2",width=4)
        draw_rtl(draw, (width-120,top+65), label, subtitle, "#29123d", anchor="rm")
        draw_rtl(draw, (width-120,top+140), time, body, "#29123d", anchor="rm")
        # Deliberately neutral QR placeholder: never pretend a decorative matrix is a valid QR.
        qx,qy=115,top+35
        draw.rectangle((qx,qy,qx+130,qy+130),fill="#ffffff",outline="#333333",width=3)
        draw.text((qx+65,qy+65),"QR\nTEST",font=small,fill="#333333",anchor="mm",align="center")
        targets.append({"id":f"poster-time-{i+1}","kind":"raster_text","text":time,"bbox":[width-650,top+105,width-95,top+180],"language":"ar","direction":"rtl","protected_regions":["meeting_label","qr_placeholder","other_row"]})
    image_path=out/"synthetic_meeting_poster_ar.png"
    image.save(image_path,optimize=False)
    return {"id":"synthetic-meeting-poster-ar","image":image_path.name,"source_type":"raster_image","page_size_px":[width,height],"targets":targets,"privacy":"synthetic_content_only","qr_note":"QR blocks are explicit placeholders, not scannable codes."}


def generate(out_dir: str | Path):
    if not features.check_feature("raqm"):
        raise RuntimeError("Pillow must include libraqm for correctly shaped Arabic benchmark text.")
    out=Path(out_dir)
    out.mkdir(parents=True,exist_ok=True)
    cases=[make_attendance(out),make_poster(out)]
    manifest={"schema_version":1,"generated_by":"benchmarks/generate_editing_fixtures.py","cases":cases}
    (out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir",default="build/editing-fixtures")
    args=parser.parse_args()
    manifest=generate(args.output_dir)
    print(json.dumps({"output_dir":str(Path(args.output_dir)),"cases":[c["id"] for c in manifest["cases"]]},ensure_ascii=False))


if __name__=="__main__":
    main()

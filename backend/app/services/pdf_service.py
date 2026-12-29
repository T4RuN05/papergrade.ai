import shutil
import io
import gc
import json
import os
from pathlib import Path
from typing import List, Tuple, Optional, Dict, Any
import fitz  # PyMuPDF
from PIL import Image, ImageOps

from backend.app.config import settings

class PDFService:
    @staticmethod
    def validate_file(file_path: Path, max_size_mb: int = 50) -> Tuple[bool, str]:
        if not file_path.exists():
            return False, "File does not exist."
        size_mb = file_path.stat().st_size / (1024 * 1024)
        if size_mb > max_size_mb:
            return False, f"File size {size_mb:.1f}MB exceeds limit of {max_size_mb}MB."
        suffix = file_path.suffix.lower()
        if suffix not in [".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp"]:
            return False, f"Unsupported file extension {suffix}. Supported: PDF, PNG, JPG, JPEG, WEBP, BMP."
        return True, ""

    @staticmethod
    def _image_to_upright_pdf_bytes(img_path: Path) -> bytes:
        """
        Loads an image, normalizes its orientation via EXIF transposition (e.g. mobile photos),
        and returns PDF bytes for canonical assembly.
        """
        try:
            with Image.open(img_path) as img:
                transposed = ImageOps.exif_transpose(img)
                if transposed.mode in ("RGBA", "P", "LA"):
                    transposed = transposed.convert("RGB")
                buf = io.BytesIO()
                transposed.save(buf, format="PDF", resolution=150.0)
                return buf.getvalue()
        except Exception:
            img_doc = fitz.open(str(img_path))
            try:
                return img_doc.convert_to_pdf()
            finally:
                img_doc.close()

    @staticmethod
    def files_to_canonical_pdf(file_paths: List[Path], output_pdf_path: Path) -> Path:
        """
        Converts one or more files (PDFs and/or images) into a single upright multi-page PDF using PyMuPDF.
        """
        output_pdf_path.parent.mkdir(parents=True, exist_ok=True)
        if not file_paths:
            raise ValueError("No files provided for PDF assembly.")

        # If exactly one PDF file, copy directly
        if len(file_paths) == 1 and file_paths[0].suffix.lower() == ".pdf":
            if file_paths[0].resolve() != output_pdf_path.resolve():
                shutil.copy2(file_paths[0], output_pdf_path)
            return output_pdf_path

        doc = fitz.open()
        try:
            for p in file_paths:
                ext = p.suffix.lower()
                if ext == ".pdf":
                    sub_doc = fitz.open(str(p))
                    try:
                        doc.insert_pdf(sub_doc)
                    finally:
                        sub_doc.close()
                elif ext in [".png", ".jpg", ".jpeg", ".webp", ".bmp"]:
                    pdf_bytes = PDFService._image_to_upright_pdf_bytes(p)
                    img_pdf = fitz.open("pdf", pdf_bytes)
                    try:
                        doc.insert_pdf(img_pdf)
                    finally:
                        img_pdf.close()
            doc.save(str(output_pdf_path))
        finally:
            doc.close()
        return output_pdf_path

    @staticmethod
    def images_to_pdf(image_paths: List[Path], output_pdf_path: Path) -> Path:
        """
        Converts one or more image files into a single upright multi-page PDF using PyMuPDF.
        """
        output_pdf_path.parent.mkdir(parents=True, exist_ok=True)
        if not image_paths:
            raise ValueError("No images provided for PDF conversion.")

        doc = fitz.open()
        try:
            for p in image_paths:
                pdf_bytes = PDFService._image_to_upright_pdf_bytes(p)
                img_pdf = fitz.open("pdf", pdf_bytes)
                doc.insert_pdf(img_pdf)
                img_pdf.close()
            doc.save(str(output_pdf_path))
        finally:
            doc.close()
        return output_pdf_path

    @staticmethod
    def get_page_image_path(renders_dir: Path, page_num: int) -> Path:
        """
        Returns the path to a rendered page image, preferring .jpg and falling back to .png.
        """
        jpg_path = renders_dir / f"page_{page_num}.jpg"
        if jpg_path.exists():
            return jpg_path
        png_path = renders_dir / f"page_{page_num}.png"
        if png_path.exists():
            return png_path
        return jpg_path

    # Identity of the PDF revision + render settings a directory's JPEGs came from.
    # Kept beside the page images so a rebuilt PDF (new mtime/size/page count) or a
    # changed DPI can never be served stale pixels out of the reuse cache.
    RENDER_MANIFEST_NAME = ".render_meta.json"

    @staticmethod
    def _render_manifest_path(dest_dir: Path) -> Path:
        return dest_dir / PDFService.RENDER_MANIFEST_NAME

    @staticmethod
    def _read_render_manifest(dest_dir: Path) -> Optional[dict]:
        try:
            with open(PDFService._render_manifest_path(dest_dir), "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    @staticmethod
    def _write_render_manifest(dest_dir: Path, manifest: dict) -> None:
        target = PDFService._render_manifest_path(dest_dir)
        tmp = dest_dir / (PDFService.RENDER_MANIFEST_NAME + ".tmp")
        try:
            tmp.write_text(json.dumps(manifest), encoding="utf-8")
            os.replace(tmp, target)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass

    @staticmethod
    def discard_page_images(renders_dir: Path) -> int:
        """
        Removes page rasters (and their freshness manifest) from a render directory.
        Page JPEGs are an in-run cache for the model call; the review UI renders the
        PDF client-side and every crop path re-rasterizes on demand, so nothing is
        supposed to outlive the grading run that produced them.
        """
        if not renders_dir.is_dir():
            return 0
        removed = 0
        for pattern in ("page_*.jpg", "page_*.png"):
            for path in renders_dir.glob(pattern):
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    pass
        try:
            PDFService._render_manifest_path(renders_dir).unlink(missing_ok=True)
        except OSError:
            pass
        return removed

    @staticmethod
    def render_pdf_pages_to_images(
        pdf_path: Path,
        submission_id: str,
        dpi: int = 120,
        reuse_if_fresh: bool = False,
    ) -> List[Path]:
        """
        Renders each PDF page into a high-res JPEG (quality=80, 120 DPI) used by the
        multimodal grading call and by on-demand crop generation.
        Safeguards against server disk exhaustion with 2GB disk space guard.

        ``reuse_if_fresh`` returns the existing JPEGs when they were rendered from
        this exact PDF revision (mtime_ns + size + page count) at this exact DPI,
        and re-renders otherwise. Never keyed on file existence alone.
        """
        if not pdf_path.exists():
            return []
        dest_dir = settings.RENDERS_DIR / submission_id
        dest_dir.mkdir(parents=True, exist_ok=True)

        doc = fitz.open(str(pdf_path))
        try:
            page_count = len(doc)
            stat = pdf_path.stat()
            manifest = {
                "pdf_path": str(pdf_path),
                "pdf_mtime_ns": stat.st_mtime_ns,
                "pdf_size": stat.st_size,
                "page_count": page_count,
                "dpi": int(dpi),
            }

            if reuse_if_fresh:
                cached = PDFService._read_render_manifest(dest_dir)
                if cached and all(
                    cached.get(key) == manifest[key]
                    for key in ("pdf_mtime_ns", "pdf_size", "page_count", "dpi")
                ):
                    expected = [dest_dir / f"page_{i + 1}.jpg" for i in range(page_count)]
                    if all(p.exists() and p.stat().st_size > 0 for p in expected):
                        return expected

            # Disk space guard: ensure at least 2 GB free space
            if shutil.disk_usage(dest_dir).free < 2 * 1024 * 1024 * 1024:
                raise RuntimeError(f"Low disk space on server: < 2GB free space in {dest_dir}")

            rendered_paths = []
            for page_num in range(page_count):
                page = doc[page_num]
                pix = page.get_pixmap(dpi=dpi)
                if pix.alpha:
                    pix = fitz.Pixmap(fitz.csRGB, pix)
                page_img_path = dest_dir / f"page_{page_num + 1}.jpg"
                pix.pil_save(str(page_img_path), format="JPEG", quality=80)
                rendered_paths.append(page_img_path)
                del pix

            PDFService._write_render_manifest(dest_dir, manifest)
            return rendered_paths
        finally:
            doc.close()
            gc.collect()

    @staticmethod
    def render_answer_region_bytes(
        pdf_path: Path,
        page_number: int,
        region: Optional[dict] = None,
        dpi: int = 120,
        quality: int = 85,
    ) -> Tuple[bytes, str]:
        """
        Rasterizes one page (or one normalized region of it) straight to JPEG bytes.

        Used by secondary re-evaluation, which only needs the pixels for a single model
        call: writing a page or crop to disk would leave scratch files behind for a
        request that is already finished.
        """
        if not pdf_path.exists():
            raise ValueError(f"PDF not found: {pdf_path}")
        doc = fitz.open(str(pdf_path))
        try:
            index = max(0, min(len(doc) - 1, int(page_number) - 1))
            page = doc[index]
            clip = None
            if region:
                rect = page.rect
                clip = fitz.Rect(
                    float(region["x"]) * rect.width,
                    float(region["y"]) * rect.height,
                    (float(region["x"]) + float(region["width"])) * rect.width,
                    (float(region["y"]) + float(region["height"])) * rect.height,
                )
                if clip.is_empty or clip.width < 2 or clip.height < 2:
                    clip = None
            pix = page.get_pixmap(dpi=dpi, clip=clip)
            if pix.alpha:
                pix = fitz.Pixmap(fitz.csRGB, pix)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality)
            del img, pix
            return buf.getvalue(), "image/jpeg"
        finally:
            doc.close()
            gc.collect()

    @staticmethod
    def _build_orientation_triptych(im: Image.Image) -> bytes:
        """
        Build a side-by-side 3-panel composite image (PANEL A = 0 deg original,
        PANEL B = 90 deg CW, PANEL C = 270 deg CW) so the vision model performs
        a purely visual upright-panel comparison instead of mental CW/CCW rotation.
        """
        from PIL import ImageDraw

        panels = [
            ("PANEL A", im),
            ("PANEL B", im.rotate(-90, expand=True)),
            ("PANEL C", im.rotate(-270, expand=True)),
        ]
        cell_w, cell_h = 336, 400
        header_h = 32
        gap = 6
        total_w = 3 * cell_w + 4 * gap
        total_h = cell_h + header_h + 2 * gap
        canvas = Image.new("RGB", (total_w, total_h), (24, 24, 28))
        draw = ImageDraw.Draw(canvas)

        for idx, (label, pim) in enumerate(panels):
            x0 = gap + idx * (cell_w + gap)
            y0 = gap
            draw.rectangle([x0, y0, x0 + cell_w, y0 + header_h], fill=(42, 42, 52))
            draw.text((x0 + cell_w // 2 - 22, y0 + 10), label, fill=(255, 255, 255))
            thumb = pim.copy()
            thumb.thumbnail((cell_w - 8, cell_h - 8))
            px = x0 + (cell_w - thumb.width) // 2
            py = y0 + header_h + (cell_h - thumb.height) // 2
            canvas.paste(thumb, (px, py))

        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=82)
        return buf.getvalue()

    @staticmethod
    def normalize_landscape_pages_if_needed(
        pdf_path: Path,
        submission_id: str,
        storage_key: Optional[str] = None,
        exam_id: Optional[str] = None,
        aspect_threshold: float = 1.15,
    ) -> Dict[str, Any]:
        """
        Deterministically normalize genuinely sideways landscape PDF pages to upright
        portrait (baked pixels, rotation=0) BEFORE fresh grading runs.

        Skips submissions that already have `answer_regions` so manually-adjusted boxes
        are never shifted. Fail-open on any orientation-API error.
        """
        try:
            if not pdf_path or not pdf_path.exists():
                return {"rotated_pages": [], "skipped": "missing_pdf"}

            # Guard 1: never rotate a submission that already has persisted answer_regions
            from sqlalchemy import select, func
            from backend.app.db.session import get_session
            from backend.app.db.models import Answer, AnswerRegion, Submission

            with get_session() as db:
                existing_region_cnt = db.scalar(
                    select(func.count(AnswerRegion.id))
                    .join(Answer, Answer.id == AnswerRegion.answer_id)
                    .where(Answer.submission_id == submission_id)
                ) or 0
                if existing_region_cnt > 0:
                    return {"rotated_pages": [], "skipped": "existing_regions"}

            # Guard 2: scan for landscape pages (width > height * threshold)
            doc = fitz.open(str(pdf_path))
            thumbnails: List[Tuple[int, bytes]] = []
            try:
                for idx in range(len(doc)):
                    page = doc[idx]
                    rect = page.rect
                    if rect.width > rect.height * aspect_threshold:
                        scale = min(1.0, 640.0 / max(rect.width, rect.height))
                        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
                        if pix.alpha:
                            pix = fitz.Pixmap(fitz.csRGB, pix)
                        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                        thumbnails.append((idx + 1, PDFService._build_orientation_triptych(img)))
                        del img, pix
            finally:
                doc.close()

            if not thumbnails:
                return {"rotated_pages": [], "skipped": "no_landscape_pages"}

            from backend.app.gemini.client import gemini_client

            orientations = gemini_client.detect_landscape_page_orientations(
                thumbnails,
                exam_id=exam_id,
                submission_id=submission_id,
            )
            to_rotate = {
                pnum: deg
                for pnum, deg in orientations.items()
                if deg in (90, 180, 270)
            }
            if not to_rotate:
                return {"rotated_pages": [], "checked": [p for p, _ in thumbnails]}

            # Bake rotation physically into upright portrait pages (rotation=0)
            src_doc = fitz.open(str(pdf_path))
            out_doc = fitz.open()
            tmp_pdf = pdf_path.with_suffix(".upright.tmp.pdf")
            try:
                for idx in range(len(src_doc)):
                    pnum = idx + 1
                    deg = to_rotate.get(pnum, 0)
                    src_page = src_doc[idx]
                    if deg in (90, 180, 270):
                        # Render page at ~144 DPI (capped at 1920px), rotate pixels with PIL, insert upright
                        rect = src_page.rect
                        scale = min(2.0, 1920.0 / max(rect.width, rect.height, 1.0))
                        pix = src_page.get_pixmap(matrix=fitz.Matrix(scale, scale))
                        if pix.alpha:
                            pix = fitz.Pixmap(fitz.csRGB, pix)
                        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                        # PIL rotate() is counter-clockwise, so clockwise `deg` is `-deg`
                        im_rot = im.rotate(-deg, expand=True)
                        rw, rh = im_rot.size
                        buf = io.BytesIO()
                        im_rot.save(buf, format="JPEG", quality=85)
                        jpg_bytes = buf.getvalue()
                        new_page = out_doc.new_page(width=float(rw), height=float(rh))
                        new_page.insert_image(fitz.Rect(0, 0, float(rw), float(rh)), stream=jpg_bytes)
                        del im, im_rot, pix
                    else:
                        out_doc.insert_pdf(src_doc, from_page=idx, to_page=idx)
                out_doc.save(str(tmp_pdf), deflate=True)
            finally:
                out_doc.close()
                src_doc.close()

            os.replace(str(tmp_pdf), str(pdf_path))
            new_size = pdf_path.stat().st_size
            import hashlib
            new_sha256 = hashlib.sha256(pdf_path.read_bytes()).hexdigest()

            # Sync normalized PDF back to R2 under the same key
            if storage_key:
                try:
                    from backend.app.services.storage import get_storage_service
                    storage = get_storage_service()
                    storage.upload_file(pdf_path, storage_key)
                except Exception as up_exc:
                    print(f"[OrientationNormalize] R2 re-upload warning for {submission_id}: {up_exc}")

            # Clear stale local renders for this submission
            render_dir = settings.RENDERS_DIR / submission_id
            if render_dir.exists():
                shutil.rmtree(render_dir, ignore_errors=True)

            # Update DB size + sha256
            with get_session() as db:
                sub = db.scalar(select(Submission).where(Submission.id == submission_id))
                if sub:
                    sub.file_size_bytes = new_size
                    sub.sha256_hash = new_sha256
                    db.commit()

            print(
                f"[OrientationNormalize] Rotated pages {to_rotate} for {submission_id} "
                f"(new_size={new_size}B)"
            )
            return {"rotated_pages": sorted(to_rotate.items()), "new_size": new_size}
        except Exception as exc:
            print(f"[OrientationNormalize] Fail-open for {submission_id}: {exc}")
            return {"rotated_pages": [], "error": str(exc)}

    @staticmethod
    def crop_answer_region(
        page_img_path: Path,
        x: float,
        y: float,
        width: float,
        height: float,
        output_crop_path: Path,
        padding_pct: float = 0.02,
        upload_key: Optional[str] = None,
    ) -> Optional[Path]:
        """
        Crops the exact answer region from the rendered page image using normalized coordinates.
        Adds a slight margin/padding for teacher legibility.
        Local server operation only: derived crops are NEVER uploaded to remote storage.
        """
        if not page_img_path.exists():
            return None
        output_crop_path.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(page_img_path) as img:
            img_w, img_h = img.size

            crop_x = max(0, int((x - padding_pct) * img_w))
            crop_y = max(0, int((y - padding_pct) * img_h))
            crop_w = min(img_w - crop_x, int((width + 2 * padding_pct) * img_w))
            crop_h = min(img_h - crop_y, int((height + 2 * padding_pct) * img_h))

            if crop_w <= 5 or crop_h <= 5:
                return None

            cropped = img.crop((crop_x, crop_y, crop_x + crop_w, crop_y + crop_h))
            cropped.save(output_crop_path, format="PNG")
            del cropped
        return output_crop_path

    @staticmethod
    def generate_annotated_pdf(
        original_pdf_path: Path,
        output_pdf_path: Path,
        graded_answers: List[dict],
        total_awarded_marks: Optional[float] = None,
        max_marks: Optional[float] = None,
        student_name: Optional[str] = None,
        roll_number: Optional[str] = None
    ) -> Optional[Path]:
        """
        Uses PyMuPDF to draw clean vector bounding boxes, color coding,
        and score badges directly onto the student PDF.
        Also adds a prominent teacher score annotation on top of page 1.
        """
        if not original_pdf_path.exists():
            return None

        output_pdf_path.parent.mkdir(parents=True, exist_ok=True)
        doc = fitz.open(str(original_pdf_path))

        # Color definitions (RGB normalized 0 to 1)
        COLOR_CORRECT = (0.05, 0.65, 0.35)     # Emerald Green
        COLOR_PARTIAL = (0.90, 0.55, 0.05)     # Amber/Orange
        COLOR_INCORRECT = (0.85, 0.15, 0.15)   # Red
        COLOR_REVIEW = (0.45, 0.25, 0.85)      # Indigo/Purple

        try:
            # 1. Draw prominent Total Score Annotation on top of Page 1
            if len(doc) > 0:
                first_page = doc[0]
                fpw = first_page.rect.width
                fph = first_page.rect.height

                # Compute total awarded & max marks if not passed
                if total_awarded_marks is None:
                    total_awarded_marks = sum(
                        float(a.get("awarded_marks", 0.0))
                        for a in graded_answers
                        if not a.get("is_extra_attempt", False)
                    )
                if max_marks is None or max_marks <= 0:
                    max_marks = sum(
                        float(a.get("max_marks", 0.0))
                        for a in graded_answers
                        if not a.get("is_extra_attempt", False)
                    )
                if max_marks <= 0:
                    max_marks = 25.0

                # Teacher grade stamp box on upper-right of Page 1
                stamp_w = 216
                stamp_h = 70
                stamp_x = max(10, fpw - stamp_w - 20)
                stamp_y = 18

                stamp_rect = fitz.Rect(stamp_x, stamp_y, stamp_x + stamp_w, stamp_y + stamp_h)

                # Outer border with soft ivory/pink background
                first_page.draw_rect(
                    stamp_rect,
                    color=(0.85, 0.12, 0.12),
                    width=2.5,
                    fill=(1.0, 0.96, 0.96),
                    fill_opacity=0.96
                )
                # Inner decorative border
                inner_rect = fitz.Rect(stamp_x + 3.5, stamp_y + 3.5, stamp_x + stamp_w - 3.5, stamp_y + stamp_h - 3.5)
                first_page.draw_rect(inner_rect, color=(0.85, 0.12, 0.12), width=0.8)

                # Header text
                first_page.insert_text(
                    fitz.Point(stamp_x + 12, stamp_y + 16),
                    "TOTAL MARKS OBTAINED",
                    fontsize=8.5,
                    color=(0.8, 0.1, 0.1),
                    fontname="helv"
                )

                # Big Score text: e.g. "20.5 / 25"
                score_str = f"{total_awarded_marks:g} / {max_marks:g}"
                first_page.insert_text(
                    fitz.Point(stamp_x + 12, stamp_y + 44),
                    score_str,
                    fontsize=24,
                    color=(0.85, 0.1, 0.1),
                    fontname="helv"
                )

                # Subtitle: Percentage & Student info
                pct = round((total_awarded_marks / max_marks) * 100, 1)
                meta_parts = []
                if roll_number:
                    meta_parts.append(str(roll_number))
                if student_name and student_name != "Student 1":
                    meta_parts.append(str(student_name)[:16])
                meta_parts.append(f"{pct}% Score")
                meta_str = " • ".join(meta_parts)

                first_page.insert_text(
                    fitz.Point(stamp_x + 12, stamp_y + 60),
                    meta_str,
                    fontsize=9,
                    color=(0.55, 0.1, 0.1),
                    fontname="helv"
                )

            # 2. Draw per-question bounding boxes and badges across pages
            for ans in graded_answers:
                qid = ans.get("question_id", "Q")
                max_m = float(ans.get("max_marks", 0.0))
                awd_m = float(ans.get("awarded_marks", 0.0))
                needs_rev = bool(ans.get("needs_review", False))
                regions = ans.get("regions", [])

                if needs_rev:
                    stroke_color = COLOR_REVIEW
                    status_text = "REVIEW"
                elif awd_m >= max_m:
                    stroke_color = COLOR_CORRECT
                    status_text = "FULL"
                elif awd_m > 0:
                    stroke_color = COLOR_PARTIAL
                    status_text = "PARTIAL"
                else:
                    stroke_color = COLOR_INCORRECT
                    status_text = "INCORRECT"

                score_label = f"[{qid}] {awd_m:g}/{max_m:g} ({status_text})"

                for r_idx, region in enumerate(regions):
                    page_num = int(region.get("page_number", 1)) - 1
                    if page_num < 0 or page_num >= len(doc):
                        continue

                    page = doc[page_num]
                    pw = page.rect.width
                    ph = page.rect.height

                    rx = float(region.get("x", 0.0)) * pw
                    ry = float(region.get("y", 0.0)) * ph
                    rw = float(region.get("width", 0.1)) * pw
                    rh = float(region.get("height", 0.05)) * ph

                    rect = fitz.Rect(rx, ry, rx + rw, ry + rh)

                    page.draw_rect(
                        rect,
                        color=stroke_color,
                        width=2.0,
                        fill=stroke_color,
                        fill_opacity=0.08
                    )

                    badge_rect = fitz.Rect(rx, max(0, ry - 16), rx + min(rw, 180), ry)
                    page.draw_rect(badge_rect, color=stroke_color, fill=stroke_color, fill_opacity=0.9)
                    page.insert_text(
                        fitz.Point(rx + 4, max(10, ry - 4)),
                        score_label if r_idx == 0 else f"[{qid}] cont.",
                        fontsize=9,
                        color=(1.0, 1.0, 1.0),
                        fontname="helv"
                    )

            doc.save(str(output_pdf_path))
        finally:
            doc.close()

        return output_pdf_path

pdf_service = PDFService()

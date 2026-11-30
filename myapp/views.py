from django.shortcuts import render, redirect, get_object_or_404
from .models import MrEvent
from .models import MrConsultation
from .models import TexSnapshot
from .models import ReadSnomedIntMap, ReadSnomedUkMap
from .forms import ReadSnomedIntMapForm, ReadSnomedUkMapForm
from .forms import TexUploadForm
from .forms import ReadSnomedMapCreateForm
from .tex_parser import parse_tex
from django.http import JsonResponse
from django.conf import settings
from .docx_parser import parse_document_xml

from django.urls import reverse
from urllib.parse import urlencode


# app/views.py
import re
import json
from django.http import HttpResponseBadRequest
from pathlib import Path
from django.views.decorators.http import require_GET
from django.views.decorators.http import require_POST

# For docx library (not fully implemented yet)
from .forms import DocxLibraryForm
import zipfile
import xml.etree.ElementTree as ET

from django.http import FileResponse, Http404

# mapping views
from django.urls import reverse_lazy
from django.views.generic import ListView, CreateView, UpdateView, DeleteView, FormView
from django.db.models import Q

import os
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django.utils.crypto import constant_time_compare

# json validation
from jsonschema import Draft202012Validator


DOCX_W_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
DOCX_W_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

DOCX_LAST_KEY = "last_docx_relpath"
DOCX_LAST_FULL_KEY = "last_docx_full_preview"
DOCX_LIBMODE_KEY = "docx_libmode"
DOCX_LAST_Q_KEY = "docx_last_q"   # optional if you have a search box you want to repopulate

# myapp/views.py
import json
import re
from django.http import JsonResponse, HttpResponseBadRequest
from django.views.decorators.http import require_POST

from .models import ReadSnomedIntMap, ReadSnomedUkMap

PREFIX_RE = re.compile(r'^(QUERY-|NEGATION-|UNCERTAIN-)', re.IGNORECASE)

def _normalize_read_code(code: str) -> str:
    c = (code or "").strip()
    c = re.sub(r'^Last Entry for\s+', '', c, flags=re.IGNORECASE).strip()
    c = PREFIX_RE.sub('', c).strip()
    return c[:10]  # enforce max length defensively

from django.views.decorators.csrf import csrf_exempt

@csrf_exempt
@require_POST
def read_snomed_lookup(request):
    """
    POST JSON: {"codes": ["03FJ", "091", ...]}
    Returns: {"results": {"03FJ": {"source":"INT","concept_id":"...","term":"..."}, ...}}
    Preference: INT first, then UK for remaining.
    """
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    codes = payload.get("codes") or []
    if not isinstance(codes, list):
        return HttpResponseBadRequest("codes must be a list")

    # normalize & de-dupe, keep a mapping back to original token
    normed = []
    seen = set()
    for c in codes:
        n = _normalize_read_code(str(c))
        if n and n not in seen:
            seen.add(n)
            normed.append(n)

    if not normed:
        return JsonResponse({"results": {}})

    results = {}

    # --- INT first ---
    int_rows = (
        ReadSnomedIntMap.objects
        .filter(read_code__in=normed)
        .values("read_code", "concept_id", "term", "description_id")
    )
    for r in int_rows:
        rc = r["read_code"]
        # if there are multiple rows for same code, first wins (good enough for sidebar)
        if rc not in results:
            results[rc] = {
                "source": "INT",
                "concept_id": r["concept_id"],
                "term": r["term"],
                "description_id": r["description_id"],
            }

    # --- UK for the remainder ---
    remaining = [c for c in normed if c not in results]
    if remaining:
        uk_rows = (
            ReadSnomedUkMap.objects
            .filter(read_code__in=remaining)
            .values("read_code", "concept_id", "term", "description_id")
        )
        for r in uk_rows:
            rc = r["read_code"]
            if rc not in results:
                results[rc] = {
                    "source": "UK",
                    "concept_id": r["concept_id"],
                    "term": r["term"],
                    "description_id": r["description_id"],
                }

    return JsonResponse({"results": results})

@require_GET
def docx_file(request):
    """
    Streams a DOCX from DOCX_LIBRARY_DIR given a relpath ?p=...
    Used by client-side docx-preview renderer.
    """
    rel = (request.GET.get("p") or "").strip()
    if not rel:
        raise Http404()

    root = Path(getattr(settings, "DOCX_LIBRARY_DIR", "")).resolve()
    docx_path = (root / rel).resolve()

    # Prevent traversal
    try:
        docx_path.relative_to(root)
    except Exception:
        raise Http404()

    if not docx_path.is_file() or docx_path.suffix.lower() != ".docx":
        raise Http404()

    # Force download? No — we want browser fetch. Use correct MIME.
    return FileResponse(
        open(docx_path, "rb"),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )



def _scan_docx_library_recursive(folder: str):
    """
    Recursively scans DOCX_LIBRARY_DIR and returns items with relative paths.

    Each item:
      - relpath: "sub/dir/file.docx" (POSIX style)
      - filename: basename
      - label: stem as human label
      - parts: ["sub","dir"] for tree
    """
    out = []
    if not folder:
        return out

    root = Path(folder)
    for p in sorted(root.rglob("*.docx")):
        if not p.is_file():
            continue

        rel = p.relative_to(root).as_posix()
        parts = list(Path(rel).parts[:-1])  # folders only
        out.append({
            "relpath": rel,
            "filename": p.name,
            "label": p.stem.replace("_", " "),
            "parts": parts,
        })

    # Sort alphabetically by label then relpath for stable list view
    out.sort(key=lambda d: (d["label"].lower(), d["relpath"].lower()))
    return out

@require_GET
def docx_library_json(request):
    folder = getattr(settings, "DOCX_LIBRARY_DIR", None)
    data = _scan_docx_library_recursive(folder)

    q = (request.GET.get("q") or "").strip().lower()
    if q:
        data = [
            d for d in data
            if q in d["label"].lower()
            or q in d["filename"].lower()
            or q in d["relpath"].lower()
        ]

    return JsonResponse({"items": data})

def _docx_preview_blocks(docx_path: Path, max_blocks: int = 500):
    """
    Dependency-free preview that extracts paragraphs + basic tables from word/document.xml.

    Returns a list of blocks:
      {"type":"p", "text":"...", "style":"Heading1|Normal|...", "is_list":bool}
      {"type":"table", "rows":[["cell","cell"], ...]}
    """
    blocks = []

    def _p_style(p_el):
        # <w:pPr><w:pStyle w:val="Heading1"/>
        ppr = p_el.find("w:pPr", DOCX_W_NS)
        if ppr is None:
            return ""
        ps = ppr.find("w:pStyle", DOCX_W_NS)
        if ps is None:
            return ""
        return ps.attrib.get(f"{{{DOCX_W_NS['w']}}}val", "") or ""

    def _p_is_list(p_el):
        # light check: <w:numPr> exists
        ppr = p_el.find("w:pPr", DOCX_W_NS)
        if ppr is None:
            return False
        return ppr.find("w:numPr", DOCX_W_NS) is not None

    def _p_text(p_el):
        # Collect text runs w:t plus w:tab and w:br
        out = []
        # iterate in document order
        for node in p_el.iter():
            tag = node.tag
            if tag == f"{{{DOCX_W_URI}}}t" and node.text:
                out.append(node.text)
            elif tag == f"{{{DOCX_W_URI}}}tab":
                out.append("\t")
            elif tag == f"{{{DOCX_W_URI}}}br":
                out.append("\n")
        # Normalize whitespace lightly
        text = "".join(out)
        # Collapse excessive internal newlines but keep intent
        text = "\n".join([ln.rstrip() for ln in text.splitlines()]).strip()
        return text

    def _tbl_rows(tbl_el):
        rows = []
        for tr in tbl_el.findall(".//w:tr", DOCX_W_NS):
            row = []
            # direct cells
            for tc in tr.findall("./w:tc", DOCX_W_NS):
                # cell text = concat of paragraphs
                cell_lines = []
                for p in tc.findall(".//w:p", DOCX_W_NS):
                    t = _p_text(p)
                    if t:
                        cell_lines.append(t)
                row.append("\n".join(cell_lines).strip())
            if row:
                rows.append(row)
        return rows

    try:
        with zipfile.ZipFile(docx_path, "r") as z:
            with z.open("word/document.xml") as f:
                xml_bytes = f.read()
        root = ET.fromstring(xml_bytes)

        body = root.find(".//w:body", DOCX_W_NS)
        if body is None:
            return []

        for child in list(body):
            if len(blocks) >= max_blocks:
                break

            if child.tag == f"{{{DOCX_W_URI}}}p":
                txt = _p_text(child)
                style = _p_style(child)
                is_list = _p_is_list(child)

                if not txt:
                    continue

                # small UX: style/list prefixes
                if is_list and not txt.startswith(("•", "-", "*")):
                    txt = "• " + txt

                blocks.append({
                    "type": "p",
                    "text": txt,
                    "style": style,
                    "is_list": is_list,
                })

            elif child.tag == f"{{{DOCX_W_URI}}}tbl":
                rows = _tbl_rows(child)
                if rows:
                    blocks.append({
                        "type": "table",
                        "rows": rows,
                    })

    except Exception:
        return []

    return blocks

# def _docx_preview_paragraphs(docx_path: Path, max_paras: int = 400):
#     """
#     V1 preview: extract paragraph text from word/document.xml (stdlib only).
#     """
#     paras = []
#     try:
#         with zipfile.ZipFile(docx_path, "r") as z:
#             with z.open("word/document.xml") as f:
#                 xml_bytes = f.read()

#         root = ET.fromstring(xml_bytes)

#         # Each paragraph is w:p, text runs are w:t
#         for p in root.findall(".//w:body/w:p", DOCX_W_NS):
#             texts = []
#             for t in p.findall(".//w:t", DOCX_W_NS):
#                 if t.text:
#                     texts.append(t.text)
#             line = "".join(texts).strip()
#             if line:
#                 paras.append(line)
#             if len(paras) >= max_paras:
#                 break

#     except Exception:
#         pass

#     return paras

def import_docx_view(request):
    """
    List/Search/Tree-select a DOCX from DOCX_LIBRARY_DIR (recursive),
    render a simple preview and show embedded codes/prompts.
    Remembers last selected docx in session so user can navigate away/back.
    """
    form = DocxLibraryForm(request.POST or None)

    # Build library choices + index every request (so new files appear immediately)
    folder = getattr(settings, "DOCX_LIBRARY_DIR", None)
    choices = [("", "— choose a document —")]
    library_index = []
    if folder:
        library_index = _scan_docx_library_recursive(folder)
        for d in library_index:
            choices.append((d["relpath"], d["label"]))
    form.fields["library_choice"].choices = choices

    # Remember last mode like import_tex
    lib_mode = request.POST.get("libmode") or request.session.get(DOCX_LIBMODE_KEY, "list")

    # ---- NEW: restore last selection on GET (and as fallback on POST) ----
    last_selected = (request.session.get("last_docx_relpath") or "").strip()
    last_full = bool(request.session.get("last_docx_full_preview", False))

    # Determine “want_full”:
    # - on POST: from checkbox
    # - on GET: restore from session (so page comes back in same mode)
    want_full = bool(request.POST.get("full_preview")) if request.method == "POST" else bool(request.session.get(DOCX_LAST_FULL_KEY, False))

    selected_name = ""
    preview_blocks = []
    read_codes = []
    full_docx_url = ""

    docx_fields_count = 0
    parser_meta = {}

    def _render_selected(relpath: str):
        """Shared: validate relpath, render either preview blocks or full preview URL, parse codes."""
        nonlocal selected_name, preview_blocks, read_codes, full_docx_url, docx_fields_count, parser_meta

        selected_name = (relpath or "").strip()
        if not selected_name:
            return

        root = Path(getattr(settings, "DOCX_LIBRARY_DIR", "")).resolve()
        docx_path = (root / selected_name).resolve()

        # Prevent traversal
        try:
            docx_path.relative_to(root)
        except Exception:
            return

        if not (docx_path.is_file() and docx_path.suffix.lower() == ".docx"):
            return

        if want_full:
            full_docx_url = reverse("docx_file") + "?" + urlencode({"p": selected_name})
            preview_blocks = []
        else:
            preview_blocks = _docx_preview_blocks(docx_path)
            full_docx_url = ""

        parsed = parse_document_xml(docx_path)
        read_codes = parsed.get("legacy_fields", [])
        parser_meta = {
            "source": parsed.get("source"),
            "count": len(read_codes),
            "codes": parsed.get("codes", []),
            "debug_log": parsed.get("debug_log", []),
        }
        docx_fields_count = len(read_codes)

    if request.method == "POST" and form.is_valid():
        selected_name = (form.cleaned_data.get("library_choice") or "").strip()

        if selected_name:
            # Normal POST selection
            _render_selected(selected_name)

            # ---- NEW: persist last selected docx + preview mode ----
            request.session["last_docx_relpath"] = selected_name
            request.session["last_docx_full_preview"] = bool(want_full)
            request.session["docx_libmode"] = lib_mode
            request.session[DOCX_LIBMODE_KEY] = lib_mode
            request.session[DOCX_LAST_FULL_KEY] = bool(want_full)
            request.session.modified = True

        else:
            # ---- NEW: if POST but nothing chosen, fall back to last selection ----
            if last_selected:
                _render_selected(last_selected)

            request.session["docx_libmode"] = lib_mode
            request.session.modified = True

    else:
        # ---- NEW: GET restore most recent docx ----
        if last_selected:
            _render_selected(last_selected)

        # Also pre-select the dropdown value on GET (so UI shows what’s restored)
        if last_selected:
            try:
                form.fields["library_choice"].initial = last_selected
            except Exception:
                pass

    context = {
        "form": form,
        "selected_docx_label": selected_name or "no document selected",
        "preview_blocks": preview_blocks,
        "full_docx_url": full_docx_url,
        "read_codes": read_codes,
        "docx_fields_count": docx_fields_count,
        "docx_parser_meta": parser_meta,
        "docx_library_index_json": json.dumps(library_index),
        "libmode": lib_mode,
        "want_full": want_full,
    }
    return render(request, "import_docx.html", context)




TARGETPATH_RE = re.compile(r'^TARGETPATH\s*=\s*(.*)\s*$', re.IGNORECASE | re.MULTILINE)

def army_grading(request):
    if request.method == "POST":
        # TODO: persist request.POST as needed
        # return redirect(...) or show a success message
        pass
    return render(request, "army_grading.html")

def naval_grading(request):
    if request.method == "POST":
        # TODO: persist request.POST as needed
        # return redirect(...) or show a success message
        pass
    return render(request, "naval_grading.html")

def raf_grading(request):
    if request.method == "POST":
        # TODO: persist request.POST as needed
        # return redirect(...) or show a success message
        pass
    return render(request, "raf_grading.html")

def _read_targetpath_from_content(text):
    """
    Find TARGETPATH=... inside the TEX header. Returns a cleaned path string or ''.
    """
    if not text:
        return ''
    m = TARGETPATH_RE.search(text)
    if not m:
        return ''
    # normalize: strip surrounding slashes/backslashes, collapse repeated slashes
    raw = m.group(1).strip()
    raw = raw.strip('\\/ ')
    # Convert Windows-style backslashes to forward slashes for consistency
    return re.sub(r'[\\/]+', '/', raw)

def _scan_tex_library(folder: str):
    """
    Returns a list of dicts describing each .tex in the library:
      - filename: actual filename (for posting back)
      - label: human label (underscores -> spaces)
      - targetpath: normalized TARGETPATH ('' if none)
      - parts: list of path segments (for building the tree on the client)
    """
    out = []
    if not folder:
        return out
    root = Path(folder)
    for p in sorted(root.glob('*.tex')):
        try:
            # Only read the first ~16KB — headers are tiny
            snippet = p.read_text(encoding='latin-1', errors='ignore')[:16384]
        except Exception:
            snippet = ''
        target = _read_targetpath_from_content(snippet)
        parts = [seg for seg in target.split('/') if seg] if target else []
        out.append({
            'filename': p.name,
            'label': p.stem.replace('_', ' '),
            'targetpath': target,
            'parts': parts,
        })
    return out

@require_GET
def tex_library_json(request):
    folder = getattr(settings, "TEX_LIBRARY_DIR", None)
    data = _scan_tex_library(folder)
    q = (request.GET.get('q') or '').strip().lower()
    if q:
        data = [d for d in data
                if q in d['label'].lower()
                or q in d['filename'].lower()
                or q in d['targetpath'].lower()]
    return JsonResponse({'items': data})

def audio_poc(request):
    return render(request, "audio_poc.html")

def audiogram_analysis(request):
    if request.method != 'POST':
        return HttpResponseBadRequest('POST only')
    payload = request.POST.get('payload', '')
    try:
        data = json.loads(payload)
    except Exception:
        return HttpResponseBadRequest('Invalid payload')

    # Pass raw arrays to the template; calculations & drawing done client-side
    return render(request, 'audiogram_analysis.html', {
        'payload_json': json.dumps(data),  # safe JSON for the page
    })


def home_view(request):
    """
    Displays the landing page.
    """
    return render(request, 'home.html')

def dental(request):
    return render(request, 'dental.html')

def event_list(request):
    """
    Displays the first 100 MrEvent records in a list view.
    """
    events = MrEvent.objects.all()[:100]
    return render(request, 'event_list.html', {'events': events})

def event_detail(request, event_id):
    """
    Displays the details of a single MrEvent record, based on the `event_id`.
    """
    event = get_object_or_404(MrEvent, id=event_id)
    return render(request, 'event_detail.html', {'event': event})

def consultation_list(request):
    """
    Displays the first 100 MrConsultation records in a list view.
    """
    consultations = MrConsultation.objects.all()[:100]
    return render(request, 'consultation_list.html', {'consultations': consultations})

def consultation_detail(request, consultation_id):
    """
    Displays the details of a single MrConsultation record, based on `consultation_id`.
    """
    consultation = get_object_or_404(MrConsultation, id=consultation_id)
    return render(request, 'consultation_detail.html', {'consultation': consultation})

def consultation_combined_view(request, consultation_id):
    """
    Displays consultation details along with related events.
    Replaces <c> in `descriptive_text` with `display_term`.
    """
    consultation = get_object_or_404(MrConsultation, id=consultation_id)
    events = MrEvent.get_events_by_consultation(consultation_id)
    
    return render(request, 'consultation_combined.html', {
        'consultation': consultation,
        'events': events
    })

def _ensure_session_key(request):
    """Guarantee we have a session_key (needed to key the snapshot)."""
    if not request.session.session_key:
        request.session.save()
    return request.session.session_key


def _build_context(controls, canvas):
    """Your existing aggregation logic, factored to reuse for POST/GET restore."""
    all_read_codes = []
    diary_read_codes = []

    # aggregate codes + build per-control hover strings
    for c in controls:
        per_ctrl = []

        # TEmisReadCode
        if getattr(c, "is_readcode", False) and getattr(c, "rc_code", None):
            label = c.rc_term or c.rc_prompt or c.name
            all_read_codes.append({"code": c.rc_code, "label": label})
            per_ctrl.append(f"{c.rc_code} — {label}")

            if getattr(c, "rc_is_question", False) and getattr(c, "rc_has_negation", False):
                neg_code = f"NEGATION-{c.rc_code}"
                neg_label = f"Not - {label}"
                all_read_codes.append({"code": neg_code, "label": neg_label})
                per_ctrl.append(f"{neg_code} — {neg_label}")

        # TEmisReadList
        if getattr(c, "is_readlist", False) and getattr(c, "options", None):
            for opt in c.options:
                if opt.code:
                    all_read_codes.append({"code": opt.code, "label": opt.label})
                    per_ctrl.append(f"{opt.code} — {opt.label}")

        # Diary (keep separate)
        if getattr(c, "is_diary", False) and getattr(c, "diary_readcode", None):
            label = c.diary_prompt or c.name
            diary_read_codes.append({"code": c.diary_readcode, "label": label})
            per_ctrl.append(f"{c.diary_readcode} — {label}")

        # attach for hover
        hover_parts = per_ctrl[:]
        if c.props.get("TextAuto"):   # NEW
            hover_parts.append(
                f"Auto-Entered Text: {c.props['TextAuto']}"
            )
        setattr(c, "hover_codes", "\n".join(hover_parts))

    # de-dup
    all_read_codes   = _uniq_by_code(all_read_codes)
    diary_read_codes = _uniq_by_code(diary_read_codes)

    # canvas size (fallback)
    if controls:
        canvas["width"]  = max((c.x + c.width)  for c in controls) + 10
        canvas["height"] = max((c.y + c.height) for c in controls) + 10

    return all_read_codes, diary_read_codes, canvas


def import_tex_view(request):
    """Upload or load a library TEX; persist last render in a per-session snapshot."""
    form = TexUploadForm(request.POST or None, request.FILES or None)

    # Rebuild library choices on each request so newly added files appear.
    library_index = []
    if hasattr(form.fields["library_choice"], "choices"):
        folder = getattr(settings, "TEX_LIBRARY_DIR", None)
        choices = [("", "— choose a TEX file —")]
        if folder:
            library_index = _scan_tex_library(folder)
            for d in library_index:
                choices.append((d['filename'], d['label']))
        form.fields["library_choice"].choices = choices

    controls = []
    canvas = {"width": 0, "height": 0}

    lib_mode = request.POST.get("libmode") or request.session.get("libmode", "list")

    # Try to restore prior snapshot
    snap = None
    last_id = request.session.get("last_tex_id")
    if last_id:
        snap = TexSnapshot.objects.filter(id=last_id).first()

    content = None
    src_name = None

    if request.method == "POST" and form.is_valid():
        # Prefer library selection if provided
        lib_choice = form.cleaned_data.get("library_choice") or ""
        if lib_choice:
            # sanitize to basename; prevent traversal
            lib_file = Path(getattr(settings, "TEX_LIBRARY_DIR", "")) / Path(lib_choice).name
            if lib_file.is_file() and lib_file.suffix.lower() == ".tex":
                content = lib_file.read_text(encoding="latin-1", errors="ignore")
                src_name = lib_file.name
            else:
                return HttpResponseBadRequest("Invalid library selection.")
        elif form.cleaned_data.get("tex_file"):
            # Regular upload
            tex_file = form.cleaned_data["tex_file"]
            content = tex_file.read().decode("latin-1", errors="ignore")
            src_name = getattr(tex_file, "name", "upload.tex")

        if content is not None:
            session_key = _ensure_session_key(request)
            snap, _ = TexSnapshot.objects.update_or_create(
                session_key=session_key,
                defaults={
                    "qualified_name": src_name or "",
                    "blob": content,
                }
            )
            request.session["last_tex_id"] = snap.id
            request.session.modified = True
            controls, canvas = parse_tex(content)
        elif snap:
            # valid POST but nothing provided; fall back to last snapshot if any
            controls, canvas = parse_tex(snap.blob)

        request.session["libmode"] = lib_mode
        request.session.modified = True
    elif snap:
        # GET: restore most recent render
        controls, canvas = parse_tex(snap.blob)

    # Aggregate codes + build context (your helper)
    all_read_codes, diary_read_codes, canvas = _build_context(controls, canvas)

    context = {
        "form": form,
        "controls": controls,
        "canvas": canvas,
        "all_read_codes": all_read_codes,
        "diary_read_codes": diary_read_codes,
        # demo arrays still available
        "ac_1_r": [10, 15, 5, 10, 25, 40, 55],
        "ac_1_l": [5, 5, 15, 10, 20, 25, 15],
        "ac_2_r": [5, 15, 5, -5, 5, 0, -5],
        "ac_2_l": [5, 0, 15, 5, 10, 5, 15],
        "snowfusion_url": settings.SNOWFUSION_BASE_URL,
        "tex_library_index_json": json.dumps(library_index),
        "libmode": lib_mode,
    }
    return render(request, "import_tex.html", context)


def submit_tex_form(request):
    if request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)
    posted = {}
    for key, values in request.POST.lists():
        if key == "csrfmiddlewaretoken":
            continue
        posted[key] = values if len(values) > 1 else values[0]
    return render(request, "import_tex_result.html", {"data": posted})


# utils for de-dup


def _uniq_by_code(items):
    """items: list of dicts with 'code' and 'label' -> keep first by code"""
    seen = set()
    out = []
    for it in items:
        code = it.get("code")
        if not code or code in seen:
            continue
        seen.add(code)
        out.append(it)
    return out

class ReadSnomedAdminRequiredMixin:
    """
    Simple session-based gate protected by a shared password stored in env.
    """
    def dispatch(self, request, *args, **kwargs):
        pw = os.environ.get("READ_SNOMED_ADMIN_PASSWORD", "")
        # If no password configured, lock everything (fail closed).
        if not pw:
            return render(request, "read_snomed_admin_locked.html", status=503)

        if request.session.get("read_snomed_admin_ok") is True:
            return super().dispatch(request, *args, **kwargs)

        return redirect("read_snomed_admin_unlock")


@require_http_methods(["GET", "POST"])
def read_snomed_admin_unlock(request):
    pw = os.environ.get("READ_SNOMED_ADMIN_PASSWORD", "")
    if not pw:
        return render(request, "read_snomed_admin_locked.html", status=503)

    error = ""
    if request.method == "POST":
        entered = (request.POST.get("password") or "")
        if constant_time_compare(entered, pw):
            request.session["read_snomed_admin_ok"] = True
            # send them to INT list by default (change if you want)
            return redirect("read_snomed_int_list")
        error = "Incorrect password."

    return render(request, "read_snomed_admin_unlock.html", {"error": error})


@require_http_methods(["POST"])
def read_snomed_admin_lock(request):
    request.session.pop("read_snomed_admin_ok", None)
    return redirect("read_snomed_admin_unlock")

class _BaseMapListView(ListView):
    template_name = "read_snomed_map_list.html"
    paginate_by = 50
    context_object_name = "rows"

    def get_queryset(self):
        qs = super().get_queryset().order_by("read_code")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(read_code__icontains=q) |
                Q(concept_id__icontains=q) |
                Q(description_id__icontains=q) |
                Q(term__icontains=q)
            )
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["q"] = (self.request.GET.get("q") or "").strip()
        ctx["table_label"] = getattr(self, "table_label", "Map")
        ctx["base_url"] = getattr(self, "base_url", "")
        return ctx


class ReadSnomedIntMapList(ReadSnomedAdminRequiredMixin, _BaseMapListView):
    model = ReadSnomedIntMap
    table_label = "Read → SNOMED (INT preferred)"
    base_url = "read_snomed_int"


class ReadSnomedUkMapList(ReadSnomedAdminRequiredMixin, _BaseMapListView):
    model = ReadSnomedUkMap
    table_label = "Read → SNOMED (UK extension)"
    base_url = "read_snomed_uk"


class ReadSnomedIntMapCreate(ReadSnomedAdminRequiredMixin, CreateView):
    model = ReadSnomedIntMap
    form_class = ReadSnomedIntMapForm
    template_name = "read_snomed_map_form.html"
    success_url = reverse_lazy("read_snomed_int_list")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["table_label"] = "INT"
        ctx["cancel_url"] = reverse_lazy("read_snomed_int_list")
        return ctx


class ReadSnomedIntMapUpdate(ReadSnomedAdminRequiredMixin, UpdateView):
    model = ReadSnomedIntMap
    form_class = ReadSnomedIntMapForm
    template_name = "read_snomed_map_form.html"
    success_url = reverse_lazy("read_snomed_int_list")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["table_label"] = "INT"
        ctx["cancel_url"] = reverse_lazy("read_snomed_int_list")
        return ctx


class ReadSnomedIntMapDelete(ReadSnomedAdminRequiredMixin, DeleteView):
    model = ReadSnomedIntMap
    template_name = "read_snomed_map_confirm_delete.html"
    success_url = reverse_lazy("read_snomed_int_list")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["table_label"] = "INT"
        ctx["cancel_url"] = reverse_lazy("read_snomed_int_list")
        return ctx


class ReadSnomedUkMapCreate(ReadSnomedAdminRequiredMixin, CreateView):
    model = ReadSnomedUkMap
    form_class = ReadSnomedUkMapForm
    template_name = "read_snomed_map_form.html"
    success_url = reverse_lazy("read_snomed_uk_list")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["table_label"] = "UK"
        ctx["cancel_url"] = reverse_lazy("read_snomed_uk_list")
        return ctx


class ReadSnomedUkMapUpdate(ReadSnomedAdminRequiredMixin, UpdateView):
    model = ReadSnomedUkMap
    form_class = ReadSnomedUkMapForm
    template_name = "read_snomed_map_form.html"
    success_url = reverse_lazy("read_snomed_uk_list")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["table_label"] = "UK"
        ctx["cancel_url"] = reverse_lazy("read_snomed_uk_list")
        return ctx


class ReadSnomedUkMapDelete(DeleteView):
    model = ReadSnomedUkMap
    template_name = "read_snomed_map_confirm_delete.html"
    success_url = reverse_lazy("read_snomed_uk_list")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["table_label"] = "UK"
        ctx["cancel_url"] = reverse_lazy("read_snomed_uk_list")
        return ctx

class ReadSnomedMapCreate(ReadSnomedAdminRequiredMixin, FormView):
    template_name = "read_snomed_map_form.html"
    form_class = ReadSnomedMapCreateForm

    def get_initial(self):
        initial = super().get_initial()
        ds = (self.request.GET.get("ds") or "").strip().upper()
        if ds in ("INT", "UK"):
            initial["dataset"] = ds
        return initial

    def form_valid(self, form):
        ds = form.cleaned_data["dataset"]
        data = {
            "read_code": form.cleaned_data["read_code"],
            "concept_id": form.cleaned_data["concept_id"],
            "description_id": form.cleaned_data["description_id"],
            "term": form.cleaned_data["term"],
        }
        if ds == "UK":
            ReadSnomedUkMap.objects.create(**data)
            return super().form_valid(form)  # uses get_success_url
        ReadSnomedIntMap.objects.create(**data)
        return super().form_valid(form)

    def get_success_url(self):
        ds = (self.request.POST.get("dataset") or "INT").upper()
        return reverse_lazy("read_snomed_uk_list" if ds == "UK" else "read_snomed_int_list")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["is_create"] = True
        ctx["cancel_url"] = reverse_lazy("read_snomed_int_list")  # sensible default
        return ctx

@require_POST
def validate_mercury_template(request):
    """
    Validate a Mercury template against the supplied
    JSON Schema Draft 2020-12.
    """

    schema_path = (
        Path(settings.BASE_DIR)
        / "myapp"
        / "static"
        / "myapp"
        / "js"
        / "schemas"
        / "mercury-template.schema.json"
    )

    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({
            "valid": False,
            "errors": [{
                "path": "/",
                "message": "Invalid JSON payload"
            }]
        }, status=400)

    try:
        with schema_path.open(encoding="utf-8") as f:
            schema = json.load(f)

        validator = Draft202012Validator(schema)

        errors = [
            {
                "path": "/" + "/".join(
                    str(p) for p in error.absolute_path
                ),
                "message": error.message,
                "validator": error.validator
            }
            for error in validator.iter_errors(payload)
        ]

        return JsonResponse({
            "valid": not errors,
            "errors": errors
        })

    except Exception:
        return JsonResponse({
            "valid": False,
            "errors": [{
                "path": "/",
                "message": "Server-side schema validation failed"
            }]
        }, status=500)
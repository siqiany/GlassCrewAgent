from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "MatOptAgent_current_hierarchical_CVAE_rewrite_v3.docx"
FIGURE_DIR = ROOT / "figures" / "hierarchical_cvae"

INK = "1D2733"
TEAL = "006D77"
TEAL_DARK = "004E57"
TEAL_LIGHT = "E8F3F4"
BLUE_LIGHT = "EAF1F8"
AMBER_LIGHT = "FFF4D6"
GREY_LIGHT = "F3F5F7"
GREY = "64717D"
WHITE = "FFFFFF"
RED = "9C2F2F"


def set_run_font(run, name="Times New Roman", size=11.5, bold=None, italic=None,
                 colour=INK):
    run.font.name = name
    run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), name)
    run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), name)
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    run.font.color.rgb = RGBColor.from_string(colour)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic


def set_cell_fill(cell, colour):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), colour)


def set_cell_margins(cell, top=80, start=120, bottom=80, end=120):
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for side, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{side}"))
        if node is None:
            node = OxmlElement(f"w:{side}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def set_repeat_table_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    tr_pr.append(repeat)


def prevent_row_split(row):
    tr_pr = row._tr.get_or_add_trPr()
    cant_split = OxmlElement("w:cantSplit")
    tr_pr.append(cant_split)


def set_table_geometry(table, widths_dxa):
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(sum(widths_dxa)))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_ind = tbl_pr.find(qn("w:tblInd"))
    if tbl_ind is None:
        tbl_ind = OxmlElement("w:tblInd")
        tbl_pr.append(tbl_ind)
    tbl_ind.set(qn("w:w"), "120")
    tbl_ind.set(qn("w:type"), "dxa")
    grid = table._tbl.tblGrid
    for child in list(grid):
        grid.remove(child)
    for width in widths_dxa:
        col = OxmlElement("w:gridCol")
        col.set(qn("w:w"), str(width))
        grid.append(col)
    for row in table.rows:
        prevent_row_split(row)
        for cell, width in zip(row.cells, widths_dxa):
            cell.width = Inches(width / 1440)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            set_cell_margins(cell)
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_w = tc_pr.find(qn("w:tcW"))
            if tc_w is None:
                tc_w = OxmlElement("w:tcW")
                tc_pr.append(tc_w)
            tc_w.set(qn("w:w"), str(width))
            tc_w.set(qn("w:type"), "dxa")


def style_table_text(table, header=True, size=9.2):
    for row_i, row in enumerate(table.rows):
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.line_spacing = 1.05
                for run in p.runs:
                    set_run_font(run, name="Arial", size=size,
                                 bold=(header and row_i == 0),
                                 colour=(WHITE if header and row_i == 0 else INK))
        if header and row_i == 0:
            for cell in row.cells:
                set_cell_fill(cell, TEAL_DARK)
            set_repeat_table_header(row)


def add_table(doc, headers, rows, widths_dxa, font_size=9.2):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for cell, header in zip(table.rows[0].cells, headers):
        cell.text = header
    for values in rows:
        cells = table.add_row().cells
        for cell, value in zip(cells, values):
            cell.text = str(value)
    set_table_geometry(table, widths_dxa)
    style_table_text(table, header=True, size=font_size)
    return table


def shade_paragraph(paragraph, fill, border=TEAL):
    p_pr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    p_pr.append(shd)
    p_bdr = OxmlElement("w:pBdr")
    left = OxmlElement("w:left")
    left.set(qn("w:val"), "single")
    left.set(qn("w:sz"), "18")
    left.set(qn("w:space"), "5")
    left.set(qn("w:color"), border)
    p_bdr.append(left)
    p_pr.append(p_bdr)


def add_callout(doc, label, text, fill=TEAL_LIGHT, border=TEAL):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.15)
    p.paragraph_format.right_indent = Cm(0.15)
    p.paragraph_format.space_before = Pt(5)
    p.paragraph_format.space_after = Pt(8)
    p.paragraph_format.line_spacing = 1.08
    shade_paragraph(p, fill, border)
    r = p.add_run(label + "  ")
    set_run_font(r, name="Arial", size=9.5, bold=True, colour=border)
    r = p.add_run(text)
    set_run_font(r, name="Arial", size=9.5, colour=INK)
    return p


def add_body(doc, text, first=False):
    p = doc.add_paragraph(style="Normal")
    p.paragraph_format.first_line_indent = Cm(0 if first else 0.65)
    p.paragraph_format.keep_together = False
    notation = {
        "n_d": ("n", "d"),
        "ν_d": ("ν", "d"),
        "Δn_FC": ("Δn", "FC"),
        "n_F": ("n", "F"),
        "n_C": ("n", "C"),
        "p_glass": ("p", "glass"),
        "d_AD": ("d", "AD"),
        "f_m": ("f", "m"),
        "s_m": ("s", "m"),
    }
    pattern = re.compile("(" + "|".join(re.escape(key) for key in sorted(notation, key=len, reverse=True)) + ")")
    for part in pattern.split(text):
        if not part:
            continue
        if part in notation:
            base, sub = notation[part]
            r = p.add_run(base)
            set_run_font(r)
            r.italic = True
            r = p.add_run(sub)
            set_run_font(r, size=9.0)
            r.font.subscript = True
            r.italic = True
        else:
            r = p.add_run(part)
            set_run_font(r)
    return p


def add_caption(doc, text):
    p = doc.add_paragraph(style="Caption")
    p.paragraph_format.keep_with_next = False
    r = p.add_run(text)
    set_run_font(r, name="Arial", size=8.7, colour=INK)
    return p


def add_math_text(parent, text):
    omath_para = OxmlElement("m:oMathPara")
    omath = OxmlElement("m:oMath")
    mr = OxmlElement("m:r")
    rpr = OxmlElement("m:rPr")
    sty = OxmlElement("m:sty")
    sty.set(qn("m:val"), "p")
    rpr.append(sty)
    mt = OxmlElement("m:t")
    mt.text = text
    mr.append(rpr)
    mr.append(mt)
    omath.append(mr)
    omath_para.append(omath)
    parent._p.append(omath_para)


def add_equation(doc, text, number):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(5)
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.keep_together = True
    add_math_text(p, f"{text}    ({number})")
    return p


def add_page_field(paragraph):
    run = paragraph.add_run()
    fld_char1 = OxmlElement("w:fldChar")
    fld_char1.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    fld_char2 = OxmlElement("w:fldChar")
    fld_char2.set(qn("w:fldCharType"), "end")
    run._r.append(fld_char1)
    run._r.append(instr)
    run._r.append(fld_char2)
    set_run_font(run, name="Arial", size=8.5, colour=GREY)


def configure_document(doc):
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.2)
    section.left_margin = Cm(2.35)
    section.right_margin = Cm(2.35)
    section.header_distance = Cm(1.25)
    section.footer_distance = Cm(1.25)

    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal._element.rPr.rFonts.set(qn("w:ascii"), "Times New Roman")
    normal._element.rPr.rFonts.set(qn("w:hAnsi"), "Times New Roman")
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    normal.font.size = Pt(11.5)
    normal.font.color.rgb = RGBColor.from_string(INK)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.15
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    for name, size, before, after, colour in (
        ("Heading 1", 16, 18, 8, TEAL_DARK),
        ("Heading 2", 13.5, 14, 6, TEAL_DARK),
        ("Heading 3", 11.5, 10, 4, TEAL),
    ):
        style = doc.styles[name]
        style.font.name = "Arial"
        style._element.rPr.rFonts.set(qn("w:ascii"), "Arial")
        style._element.rPr.rFonts.set(qn("w:hAnsi"), "Arial")
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor.from_string(colour)
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.keep_with_next = True

    caption = doc.styles["Caption"]
    caption.font.name = "Arial"
    caption.font.size = Pt(8.7)
    caption.font.color.rgb = RGBColor.from_string(INK)
    caption.paragraph_format.space_before = Pt(3)
    caption.paragraph_format.space_after = Pt(9)
    caption.paragraph_format.line_spacing = 1.05

    header = section.header
    hp = header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.LEFT
    hr = hp.add_run("MATOPTAGENT  |  CURRENT HIERARCHICAL CVAE REWRITE")
    set_run_font(hr, name="Arial", size=8.5, bold=True, colour=GREY)
    p_pr = hp._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), "B8C3CC")
    p_bdr.append(bottom)
    p_pr.append(p_bdr)

    footer = section.footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    fr = fp.add_run("Standalone revision draft  |  Page ")
    set_run_font(fr, name="Arial", size=8.5, colour=GREY)
    add_page_field(fp)


def add_title_page(doc):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(38)
    p.paragraph_format.space_after = Pt(10)
    r = p.add_run("MANUSCRIPT REPLACEMENT DRAFT")
    set_run_font(r, name="Arial", size=10, bold=True, colour=TEAL)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(8)
    r = p.add_run("Composition Generator Agent")
    set_run_font(r, name="Arial", size=26, bold=True, colour=INK)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(22)
    r = p.add_run("Current hierarchical compound CVAE: Methods, Results and boundaries")
    set_run_font(r, name="Arial", size=14, colour=TEAL_DARK)

    add_callout(
        doc,
        "DOCUMENT STATUS",
        "This is a new standalone Word file. It does not modify the original manuscript or the reorganised Methods draft. Revision markers identify the exact insertion or replacement locations and should be removed only after the text is merged into the manuscript.",
        fill=BLUE_LIGHT,
        border=TEAL_DARK,
    )

    rows = [
        ("Source manuscript", "MatOptAgent reorganised Methods draft, equation version v2"),
        ("Evidence basis", "Current code, held-out evaluation artefacts and five complete training seeds"),
        ("Model in scope", "Hierarchical compound-level CVAE only; the historical 76-element/Tg CVAE is excluded"),
        ("Prepared", "6 August 2026"),
        ("Design system", "standard_business_brief preset with named A4 academic-manuscript override; memo_masthead opening"),
    ]
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for label, value in rows:
        cells = table.add_row().cells
        cells[0].text = label
        cells[1].text = value
        set_cell_fill(cells[0], GREY_LIGHT)
    set_table_geometry(table, [2200, 7160])
    style_table_text(table, header=False, size=9.3)
    for row in table.rows:
        for run in row.cells[0].paragraphs[0].runs:
            run.bold = True

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(20)
    p.paragraph_format.space_after = Pt(4)
    r = p.add_run("ONE-SENTENCE ARGUMENT")
    set_run_font(r, name="Arial", size=9.5, bold=True, colour=TEAL)
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(0)
    r = p.add_run(
        "Within MatOptAgent, a leakage-controlled hierarchy of compound-level CVAEs generates three-property-conditioned glass recipes and ranks them with data-driven formation, property and applicability screens, while retaining experimental synthesis as the boundary of the claim."
    )
    set_run_font(r, name="Times New Roman", size=12.5, italic=True, colour=INK)
    p.add_run().add_break(WD_BREAK.PAGE)


def add_editorial_frontmatter(doc):
    doc.add_heading("Revision map", level=1)
    rows = [
        ("R-CVAE-1", "Methods > Composition Generator Agent", "Replace the complete v2 subsection and its existing Eqs. 1–5 with the manuscript-ready Methods text below."),
        ("R-CVAE-2", "Results > after system/workflow validation", "Insert the new subsection ‘Held-out performance of hierarchical compound generation’."),
        ("R-CVAE-3", "Discussion > model limitations", "Replace historical statements about oxide-only bias, Tg prediction and 76-element output with the new evidence-bounded limitation paragraph."),
        ("R-CVAE-4", "Figures", "Use the current hierarchical-CVAE figures provisionally as Figs. 2–4; renumber after whole-manuscript assembly."),
    ]
    add_table(doc, ["Marker", "Manuscript location", "Action"], rows, [1250, 3000, 5110], 9.0)

    doc.add_heading("Terminology ledger", level=1)
    rows = [
        ("hierarchical compound CVAE", "Current deployed generator family", "Do not call it the element/Tg CVAE"),
        ("compound-level glass recipe", "112-dimensional molar-fraction vector including Other", "Not a 76-element composition"),
        ("target optical-property vector", "refractive index n_d, Abbe number ν_d and mean dispersion Δn_FC = n_F − n_C", "All three are required"),
        ("chemistry expert", "oxide, halide, other or oxide–halide mixed model", "No dedicated chalcogenide expert is currently eligible"),
        ("screening estimate", "GlassNet, VITRIFY or applicability-domain output", "Not experimental validation"),
        ("sample-bootstrap CI", "Finite held-out-sample uncertainty for one checkpoint", "Not retraining variability"),
        ("across-seed SD", "Variation across five complete trainings", "Not a bootstrap interval"),
    ]
    add_table(doc, ["Canonical term", "Definition", "Avoid / boundary"], rows, [2500, 4200, 2660], 8.7)

    add_callout(
        doc,
        "AUTHOR CITATION ACTION",
        "Retain or add the manuscript’s verified primary references at first mention of SciGlass, conditional variational autoencoders, GlassNet and VITRIFY. No bibliographic entries have been invented in this replacement draft.",
        fill=AMBER_LIGHT,
        border="A56A00",
    )


def add_methods(doc):
    doc.add_heading("Manuscript-ready replacement text", level=1)
    add_callout(
        doc,
        "R-CVAE-1  |  METHODS REPLACEMENT",
        "Replace ‘Composition Generator Agent [revised in v2]’ in full, including the former Eqs. 1–5, with the text from this marker to the next revision marker.",
    )
    doc.add_heading("Composition Generator Agent", level=2)
    add_body(doc, (
        "The Composition Generator Agent performs inverse design of compound-level optical-glass recipes. Its input is a complete target vector containing refractive index, Abbe number and mean dispersion. A broad chemistry label is optional. Its output is a ranked set of explicit molar recipes accompanied by forward-property estimates, glass-formation probabilities, applicability-domain distances and provenance for the model that generated each candidate. The agent owns the generation tool, whereas the Manager Agent only delegates the design task and integrates the returned evidence."
    ), first=True)
    add_equation(doc, "t = (n_d,ν_d,Δn_FC)^T,    Δn_FC = n_F−n_C,    x ∈ Δ^111", 1)
    add_body(doc, (
        "Here, x = (x₁,…,x₁₁₂) is the compound-level molar-fraction vector and Δ¹¹¹ denotes the 112-component probability simplex. Thus, x_j ≥ 0 and Σ_j x_j = 1. The current interface requires all three optical properties as numerical inputs. It does not impute a missing target from a dataset mean, and it does not predict glass-transition temperature."
    ))

    doc.add_heading("Compound representation and leakage-controlled hierarchy", level=3)
    add_body(doc, (
        "Records were assembled from SciGlass chemical-compound recipes for which all three target properties were available. Of 29,911 source rows with complete optical properties, 29,805 passed composition-sum and property-range checks. A vocabulary was then selected using only the training partition. The retained representation contained 111 named compounds and an explicit Other component. Recipes with more than 20 mol% assigned to Other were removed, leaving 29,684 samples in the unified cache."
    ), first=True)
    add_body(doc, (
        "To prevent composition leakage, each recipe was converted to an exact canonical compound–fraction string and hashed before any expert subset was created. Composition groups were assigned once to training, validation and test partitions using split seed 2026. The retained unified cache contained 20,777 training, 4,406 validation and 4,501 test recipes. Because every expert inherited this global assignment, an overlapping recipe could contribute to several chemistry experts but could not cross partition boundaries. The vocabulary was also fixed from the training partition, preventing the validation or test data from determining the generator output space."
    ))
    add_body(doc, (
        "Each recipe was assigned continuous oxide, halide, chalcogenide and other chemistry weights. A compound containing atoms from more than one broad anion class divided its molar contribution among the matching classes. The resulting weights were normalised and were therefore allowed to represent boundary chemistries rather than forcing each recipe into a single label. A recipe entered an expert cache when the corresponding chemistry weight was at least 0.15."
    ))
    add_equation(doc, "w_r ≥ 0,    ∑_(r=1)^4 w_r = 1,    M_r(x) = 𝟙[w_r ≥ 0.15]", 2)
    add_body(doc, (
        "The eligible hierarchy comprised the unified model and four overlapping experts: oxide, halide, other and oxide–halide mixed. Their retained sample counts were 28,892, 3,626, 609 and 2,834, respectively. No dedicated chalcogenide expert met the data requirement after the complete three-property filter. Chalcogenide-containing records therefore remained represented by the unified model, but chemistry-specific chalcogenide performance is not claimed."
    ))

    doc.add_heading("Sparse conditional variational architecture", level=3)
    add_body(doc, (
        "All five generators shared the SparseCompoundCVAE architecture and the same 112-component output vocabulary. The encoder concatenated a recipe with its condition and passed the result through fully connected layers of width 256, 128 and 64. Separate linear heads produced the mean and log variance of a 12-dimensional Gaussian posterior. The decoder concatenated a latent sample with the condition, used hidden widths of 64, 128 and 256, and ended in separate compound-presence and positive-amount heads."
    ), first=True)
    add_equation(doc, "q_φ(z│x,c) = 𝒩(μ_φ(x,c),diag[σ_φ^2(x,c)]),    z = μ_φ + σ_φ⊙ε,    ε ∼ 𝒩(0,I)", 3)
    add_body(doc, (
        "For compound j, the presence head returned a logit ℓ_j and the amount head returned a_j. Their gated positive product was normalised across the vocabulary. This construction imposed non-negativity and unit sum in the network output while retaining an explicit representation of component occurrence."
    ))
    add_equation(doc, "g_j = sigmoid(ℓ_j)[softplus(a_j)+ε_0],    x̃_j = g_j/(∑_(k=1)^112 g_k)", 4)
    add_body(doc, (
        "The chemistry experts were conditioned only on the three standardised optical properties. The unified model used an eight-dimensional condition comprising the three standardised properties, four continuous chemistry weights and a chemistry-known indicator. To preserve category-free operation, every unified-model training recipe was presented twice: once with its chemistry weights and indicator equal to one, and once with zeroed weights and indicator equal to zero. The effective unified training set therefore contained 41,554 observations derived from 20,777 unique training recipes."
    ))

    doc.add_heading("Training objective and optimisation", level=3)
    add_body(doc, (
        "Training balanced fraction-level reconstruction, distributional similarity, sparse component recognition and latent regularisation. Compound presence was defined at a molar-fraction threshold τ = 0.005. Jensen–Shannon divergence was evaluated between the true and reconstructed simplex vectors, and binary cross-entropy supervised the presence logits."
    ), first=True)
    add_equation(doc, "ℒ = 20ℒ_MSE + 2ℒ_L1 + 2ℒ_JS + 0.5ℒ_presence + βℒ_KL", 5)
    add_equation(doc, "ℒ_KL = −1/2 ∑_(h=1)^H (1 + ln σ_h^2 − μ_h^2 − σ_h^2)", 6)
    add_body(doc, (
        "Formal runs used AdamW with an initial learning rate of 3 × 10⁻⁴, weight decay 10⁻⁵, batch size 128 and a maximum of 80 epochs. The KL coefficient increased linearly from 10⁻⁴ to 10⁻² over the first 50 epochs. Gradients were clipped at a norm of 5.0. A plateau scheduler halved the learning rate after five validation epochs without improvement, and early stopping restored the parameter state with the lowest validation objective. Five complete trainings used seeds 11, 22, 33, 44 and 55 while retaining the same global composition-group split."
    ))

    doc.add_heading("Conditional sampling and candidate screening", level=3)
    add_body(doc, (
        "During generation, the tool draws 200 latent vectors per queried model by default and returns the five highest-ranked candidates. If the user omits a chemistry label, all five available models are queried, giving up to 1,000 raw decodes before rejection and deduplication. If a supported label is supplied, the search is restricted to the unified model and the matching expert when that expert exists. This routing preserves broad coverage while allowing chemistry-specific sampling without treating the experts as mutually exclusive classes."
    ), first=True)
    add_body(doc, (
        "A decoded component was retained when its fraction was at least 0.005 and its presence logit was non-negative. At least two compounds were retained, after which the recipe was renormalised. Candidates with more than 10 mol% in Other were rejected. Remaining recipes were deduplicated at approximately 0.2 mol% resolution before forward screening."
    ))
    add_body(doc, (
        "GlassNet predicted n_d, ν_d and Δn_FC for each explicit recipe, and VITRIFY provided a data-driven probability of glass formation when its model asset was available. Mean-dispersion predictions were returned to the linear scale before ranking. An applicability-domain diagnostic standardised each recipe with training-fitted parameters, projected it into a training-fitted principal-component space and measured its nearest-neighbour distance to the training partition. The 95th and 99th percentiles of the training distance distribution were 1.119 and 2.766, respectively."
    ))
    add_equation(doc, "E_prop(x,t) = √(∑_(m=1)^3 ((f_m(x)−t_m)/s_m)^2)", 7)
    add_equation(doc, "S(x) = E_prop + 2(1−p_glass) + d_AD + 0.02 max(K−6,0)", 8)
    add_body(doc, (
        "In Eqs. 7 and 8, f_m is the GlassNet estimate for property m, s_m is the corresponding training condition scale, p_glass is the VITRIFY output, d_AD is the applicability distance and K is the retained compound count. If VITRIFY is unavailable, its penalty is omitted rather than replaced by an imputed probability. The score orders computational candidates; it is neither a calibrated synthesis probability nor an experimental property measurement."
    ))

    doc.add_heading("Agent integration and evidential boundary", level=3)
    add_body(doc, (
        "The deployed tool retains the public interface generate_glass_composition, but its implementation calls the hierarchical compound generator described above. The Composition Generator Agent returns each recipe with the source model, the three forward estimates, VITRIFY probability when available, applicability distance and total score. The Reviewer Agent then checks chemistry-appropriate compositional roles, recipe normalisation and consistency among the screening signals. It does not impose oxide-specific rules on halide or mixed candidates."
    ), first=True)
    add_body(doc, (
        "GlassNet and VITRIFY are pretrained data-driven screens related to the SciGlass data domain. They are useful for prioritising candidates but are not independent experimental validation. Likewise, an in-domain applicability distance indicates proximity to the training manifold rather than manufacturability. Candidate recipes therefore remain hypotheses for subsequent physical simulation, synthesis and measurement."
    ))


def add_results(doc):
    add_callout(
        doc,
        "R-CVAE-2  |  RESULTS INSERTION",
        "Insert this subsection after the main system/workflow validation and before application-specific simulation case studies. Figure numbers 2–4 are provisional.",
    )
    doc.add_heading("Held-out performance of hierarchical compound generation", level=2)

    doc.add_heading("Evaluation design", level=3)
    add_body(doc, (
        "We evaluated the current hierarchical compound CVAE on the shared composition-group-held-out test partitions. Reconstruction used the posterior mean and reported recipe error, Jensen–Shannon divergence and component-presence F1 at a 0.5 mol% threshold. For the single-checkpoint analysis, confidence intervals were obtained from 1,000 non-parametric sample-bootstrap resamples. Conditional generation used 64 independent held-out targets per model and eight latent draws per target. Its intervals resampled complete target clusters, so draws from the same target were not treated as independent observations."
    ), first=True)
    add_body(doc, (
        "Optimisation variability was assessed separately through five complete trainings with seeds 11, 22, 33, 44 and 55. All runs used the same global split and the same maximum of 80 epochs. We report the mean and standard deviation across training seeds. These quantities answer a different question from the single-checkpoint bootstrap intervals and were therefore not pooled."
    ))

    doc.add_heading("Held-out reconstruction", level=3)
    add_body(doc, (
        "On 4,501 held-out unified-model recipes, the representative checkpoint achieved a composition RMSE of 0.01043 (95% bootstrap confidence interval, 0.00988–0.01102), a Jensen–Shannon divergence of 0.02930 (0.02802–0.03062) and a component-presence F1 of 0.8510 (0.8471–0.8548; Fig. 2). The reconstructed vectors contained no negative fractions, and their mean sum error was on the order of 10⁻⁸. These results show that the decoder retained the major recipe components while satisfying the numerical simplex constraint on composition groups that were not used for fitting or model selection."
    ), first=True)
    add_body(doc, (
        "Performance varied across chemistry experts. In the representative checkpoint, component-presence F1 was 0.8058 for oxide, 0.6248 for halide, 0.6176 for oxide–halide mixed and 0.8950 for other recipes. The corresponding held-out sample counts were 4,369, 578, 446 and 93. The high estimate for the other expert should therefore be interpreted cautiously because its test set was small, whereas the weaker halide and mixed estimates identify a reproducible limitation in component recall."
    ))

    doc.add_heading("Conditional fidelity, validity and novelty", level=3)
    add_body(doc, (
        "For the unified model, all generated recipes passed the explicit-recipe acceptance checks and all candidates within each target cluster were unique at the deployed deduplication resolution (Fig. 3). Using a stricter novelty criterion based on the exact nearest training recipe in the 112-component simplex, 94.14% of candidates had an L1 distance greater than 0.10 (95% target-cluster-bootstrap confidence interval, 91.60–96.09%). Exact non-repeat was also observed, but the distance-based result provides the more informative novelty test because infinitesimal numerical changes do not count as substantive compositional novelty."
    ), first=True)
    add_body(doc, (
        "GlassNet screening placed 83.40% of unified-model candidates within a total standardised three-property error of one (78.91–87.50%), and 97.46% within two (95.70–98.83%). The mean VITRIFY glass-formation probability was 0.6240 (0.5974–0.6535). Applicability-domain coverage at the training-derived 95th-percentile threshold was 76.76% (72.27–81.25%). Thus, conditional agreement and data-domain proximity were substantial but not universal, which supports ranking and rejection rather than unqualified acceptance of every generated recipe."
    ))

    doc.add_heading("Five-seed reproducibility", level=3)
    add_body(doc, (
        "Across five complete trainings, the unified model retained stable reconstruction performance: composition RMSE was 0.01055 ± 0.00039, Jensen–Shannon divergence was 0.03015 ± 0.00148 and component-presence F1 was 0.8477 ± 0.0046 (mean ± standard deviation across seeds). Removing the chemistry label at test time produced an F1 of 0.8474 ± 0.0046, indicating that the duplicated known/unknown training design preserved category-free operation without a material loss in reconstruction accuracy."
    ), first=True)
    rows = [
        ("Unified", "4,501", "0.01055 ± 0.00039", "0.03015 ± 0.00148", "0.8477 ± 0.0046"),
        ("Unified, chemistry unspecified", "4,501", "0.01056 ± 0.00042", "0.03023 ± 0.00151", "0.8474 ± 0.0046"),
        ("Oxide", "4,369", "0.01416 ± 0.00100", "0.04677 ± 0.00433", "0.7918 ± 0.0099"),
        ("Halide", "578", "0.03540 ± 0.00279", "0.15261 ± 0.01660", "0.6436 ± 0.0258"),
        ("Oxide–halide mixed", "446", "0.03641 ± 0.00186", "0.15636 ± 0.01175", "0.6256 ± 0.0150"),
        ("Other", "93", "0.00986 ± 0.00036", "0.02138 ± 0.00180", "0.9143 ± 0.0038"),
    ]
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(3)
    r = p.add_run("Table X | Five-seed held-out reconstruction performance.")
    set_run_font(r, name="Arial", size=9, bold=True, colour=INK)
    add_table(doc, ["Model", "Test n", "Composition RMSE", "Jensen–Shannon divergence", "Presence F1"], rows,
              [2400, 900, 2100, 2200, 1760], 8.2)
    add_caption(doc, "Values are mean ± standard deviation across five complete training seeds under a fixed composition-group split. Test n is the fixed number of held-out recipes and is not multiplied by the number of seeds.")

    add_body(doc, (
        "The across-seed results confirmed the chemistry-dependent limitation. Halide and oxide–halide mixed experts showed both lower component-presence F1 and larger seed-to-seed variation than the unified and oxide models. The other expert had the highest F1 but only 93 held-out recipes. These specialists should therefore be treated as proposal sources within an ensemble of routes, not as evidence that each chemistry domain is equally well learned."
    ))

    doc.add_heading("Illustrative screened candidate", level=3)
    add_body(doc, (
        "For an illustrative target of n_d = 1.60, ν_d = 40 and Δn_FC = 0.015, the deployed hierarchy retained 981 candidates after deduplication. Its highest-ranked candidate was 64.95SiO₂–16.76Na₂O–13.21TiO₂–2.67B₂O₃–2.40K₂O mol%. GlassNet estimated n_d = 1.60057, ν_d = 38.5628 and Δn_FC = 0.014129. VITRIFY returned a glass-formation probability of 0.948, and the applicability distance was 0.136, below the training-derived 95th-percentile threshold of 1.119. This example illustrates the ranking record returned to the agent; it is not evidence that the recipe has been synthesised or measured."
    ), first=True)


def add_figures(doc):
    doc.add_heading("Associated current figure set", level=2)
    add_callout(
        doc,
        "R-CVAE-4  |  PROVISIONAL FIGURE PLACEMENT",
        "The three figures below were generated from the current hierarchical model outputs. Use provisional numbering until the complete manuscript figure order is fixed.",
        fill=BLUE_LIGHT,
        border=TEAL_DARK,
    )
    figures = [
        ("Fig1_current_CVAE_reconstruction.png", "Figure 2 | Reconstruction performance of the hierarchical compound CVAE. Training and validation objectives, component-presence F1, recipe-level Jensen–Shannon divergence, component counts and chemistry-resolved unified-model performance are shown for composition-group-held-out data. Intervals are based on 1,000 sample-bootstrap resamples."),
        ("Fig2_current_CVAE_conditional_generation.png", "Figure 3 | Conditional generation quality of the hierarchical compound CVAE. Forward-model property agreement, standardised target error, explicit-recipe acceptance, uniqueness, distance-based novelty, applicability-domain coverage and the fidelity–diversity relation are evaluated for 64 targets and eight latent draws per target. GlassNet and VITRIFY provide screening estimates, not experimental measurements."),
        ("Fig3_current_CVAE_latent_domain.png", "Figure 4 | Latent-space continuity and applicability-domain diagnostics. Latent interpolation is assessed using a training-partition forward proxy, and generated candidates are related to their applicability distance and conditional error. The forward proxy diagnoses latent continuity and is not independent validation."),
    ]
    for filename, caption in figures:
        path = FIGURE_DIR / filename
        if not path.exists():
            raise FileNotFoundError(path)
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.keep_with_next = True
        p.add_run().add_picture(str(path), width=Inches(6.25))
        add_caption(doc, caption)


def add_discussion(doc):
    add_callout(
        doc,
        "R-CVAE-3  |  DISCUSSION REPLACEMENT",
        "Replace the historical limitation text that refers to a 76-element/Tg CVAE or an oxide-only generator with the paragraph below.",
    )
    doc.add_heading("Interpretation and applicability boundary", level=2)
    add_body(doc, (
        "The hierarchical design addresses two practical weaknesses of a single undifferentiated generator. The unified model provides broad coverage and remains usable when chemistry is unspecified, whereas overlapping experts expose chemistry-dependent proposal routes without allowing the same composition to leak across data partitions. The gated amount–presence decoder also places each output directly on the non-negative composition simplex. The five-seed results indicate that the unified route is stable, but they do not support equal performance across specialist domains. Halide and oxide–halide mixed recipes remained harder to reconstruct, and no dedicated chalcogenide expert was supported by the available complete-property data."
    ), first=True)
    add_body(doc, (
        "The evaluation remains data-driven. GlassNet and VITRIFY are related to the SciGlass data ecosystem used to construct the generator, so their agreement should not be described as independent experimental validation. Applicability distance measures proximity to the training manifold but cannot establish glass formation, melt stability, phase separation, raw-material compatibility or optical loss. The generated recipes are therefore prioritised hypotheses. Claims of manufacturability or achieved optical performance require independent synthesis, structural characterisation and property measurements, with high-fidelity simulations used only where their physical assumptions match the proposed application."
    ))

    doc.add_heading("Claim–evidence audit", level=1)
    rows = [
        ("The unified generator reconstructs held-out compound recipes with stable error.", "4,501 group-held-out recipes; five complete seeds", "Supported"),
        ("Category-free use preserves unified-model reconstruction.", "Unknown-chemistry F1 0.8474 ± 0.0046 versus 0.8477 ± 0.0046", "Supported"),
        ("Generated candidates are numerically valid and diverse.", "Simplex output; 100% acceptance and within-target uniqueness in the formal conditional evaluation", "Supported within numerical tests"),
        ("Most unified candidates are compositionally distinct from training recipes.", "94.14% exceed nearest-training L1 distance 0.10", "Supported under stated threshold"),
        ("Every chemistry expert is equally reliable.", "Lower F1 and higher variability for halide and mixed experts; no chalcogenide expert", "Not supported"),
        ("Screened candidates possess the target properties experimentally.", "GlassNet/VITRIFY and domain distance only", "Requires synthesis and measurement"),
    ]
    add_table(doc, ["Claim", "Evidence", "Status"], rows, [4100, 3600, 1660], 8.5)

    add_callout(
        doc,
        "FINAL AUTHOR CHECKS",
        "Before merging, verify figure numbering, insert the manuscript’s checked primary citations, decide whether the illustrative candidate belongs in the main text or Supplementary Information, and ensure that the Abstract and Introduction no longer claim partial-condition imputation, Tg output, 76-element generation, convergence guarantees or experimental validation by FDTD/VASP.",
        fill=AMBER_LIGHT,
        border="A56A00",
    )


def add_document_properties(doc):
    props = doc.core_properties
    props.title = "MatOptAgent current hierarchical CVAE rewrite"
    props.subject = "Standalone Methods, Results and Discussion replacement draft"
    props.author = "Manuscript revision support"
    props.keywords = "MatOptAgent, hierarchical compound CVAE, optical glass, inverse design"
    props.comments = (
        "Source documents were not modified. Design preset: standard_business_brief; "
        "named override: A4 academic manuscript typography and memo_masthead opening."
    )


def main():
    doc = Document()
    configure_document(doc)
    add_document_properties(doc)
    add_title_page(doc)
    add_editorial_frontmatter(doc)
    add_methods(doc)
    add_results(doc)
    add_figures(doc)
    add_discussion(doc)
    doc.save(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    main()

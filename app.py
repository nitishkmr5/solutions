"""
LeetCode Solutions PDF Generator
- Scrapes LeetCode questions via GraphQL API
- Generates a properly formatted PDF with questions and solutions
- Appends new questions to the same PDF
"""

import os
import re
import json
import requests
from bs4 import BeautifulSoup
from flask import Flask, render_template, request, jsonify, send_file
from fpdf import FPDF
from pygments import highlight
from pygments.lexers import get_lexer_by_name, guess_lexer
from pygments.formatters import HtmlFormatter

app = Flask(__name__)


@app.after_request
def add_cors_headers(response):
    """Allow cross-origin requests so the frontend works from any origin."""
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
    return response


PDF_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "leetcode_solutions.pdf")
DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "questions_data.json")

# ─── Helpers ────────────────────────────────────────────────────────────────

def load_questions():
    """Load saved questions from JSON file."""
    if os.path.exists(DATA_PATH):
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_questions(questions):
    """Save questions list to JSON file."""
    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(questions, f, ensure_ascii=False, indent=2)


def extract_slug(url: str) -> str:
    """Extract the problem slug from a LeetCode URL."""
    # Handle URLs like:
    #   https://leetcode.com/problems/two-sum/
    #   https://leetcode.com/problems/two-sum/description/
    #   https://leetcode.com/problems/two-sum
    match = re.search(r"leetcode\.com/problems/([^/?#]+)", url)
    if match:
        return match.group(1).strip("/")
    raise ValueError(f"Could not extract problem slug from URL: {url}")


def scrape_leetcode(slug: str) -> dict:
    """Fetch question details from LeetCode GraphQL API."""
    url = "https://leetcode.com/graphql"
    query = """
    query getQuestionDetail($titleSlug: String!) {
      question(titleSlug: $titleSlug) {
        questionId
        questionFrontendId
        questionTitle
        content
        difficulty
        topicTags {
          name
        }
        codeSnippets {
          lang
          langSlug
          code
        }
      }
    }
    """
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": f"https://leetcode.com/problems/{slug}/",
    }
    payload = {"query": query, "variables": {"titleSlug": slug}}

    resp = requests.post(url, json=payload, headers=headers, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    if "errors" in data or not data.get("data", {}).get("question"):
        raise ValueError(f"Failed to fetch question: {slug}")

    q = data["data"]["question"]
    return {
        "id": q.get("questionFrontendId", "?"),
        "title": q.get("questionTitle", slug),
        "difficulty": q.get("difficulty", "Unknown"),
        "content_html": q.get("content", ""),
        "tags": [t["name"] for t in (q.get("topicTags") or [])],
        "slug": slug,
    }


def html_to_clean_text(html: str) -> str:
    """Convert HTML content to clean text for PDF rendering.
    
    Only inserts line breaks at block-level element boundaries.
    Inline elements (b, code, em, span, a, etc.) stay in the text flow.
    """
    from bs4 import NavigableString, Tag

    soup = BeautifulSoup(html, "html.parser")

    # Remove images and other non-text elements
    for tag in soup.find_all(["img", "svg", "video"]):
        tag.decompose()

    # Block-level elements that should cause line breaks
    BLOCK_TAGS = {
        "p", "div", "br", "hr", "li", "ul", "ol",
        "pre", "blockquote", "table", "tr",
        "h1", "h2", "h3", "h4", "h5", "h6",
    }

    # Insert newline markers before/after block-level elements
    for tag in soup.find_all(BLOCK_TAGS):
        tag.insert_before("\n")
        tag.insert_after("\n")

    # Get text without any separator — inline tags merge naturally
    text = soup.get_text()

    # Collapse multiple spaces (but not newlines) on each line
    lines = text.splitlines()
    cleaned = []
    for line in lines:
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line:
            cleaned.append(line)

    return "\n".join(cleaned)


def parse_examples_from_html(html: str) -> list:
    """Parse examples from LeetCode question HTML."""
    soup = BeautifulSoup(html, "html.parser")
    examples = []
    
    # Find all <pre> tags which typically contain examples
    pre_tags = soup.find_all("pre")
    for i, pre in enumerate(pre_tags):
        examples.append(pre.get_text().strip())
    
    return examples


# ─── PDF Generation ─────────────────────────────────────────────────────────

class LeetCodePDF(FPDF):
    """Custom PDF class for LeetCode solutions."""

    def __init__(self):
        super().__init__()
        self.set_auto_page_break(auto=True, margin=20)
        
        # Add Unicode font
        font_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
        os.makedirs(font_dir, exist_ok=True)
        
        # Try to use DejaVu fonts for Unicode support
        dejavu_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
        dejavu_bold_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        dejavu_mono_path = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
        dejavu_mono_bold_path = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
        
        if os.path.exists(dejavu_path):
            self.add_font("DejaVu", "", dejavu_path)
            self.add_font("DejaVu", "B", dejavu_bold_path)
            self.add_font("DejaVuMono", "", dejavu_mono_path)
            if os.path.exists(dejavu_mono_bold_path):
                self.add_font("DejaVuMono", "B", dejavu_mono_bold_path)
            self.use_dejavu = True
        else:
            self.use_dejavu = False

    def _set_font(self, style="", size=12):
        """Set font with DejaVu fallback."""
        if self.use_dejavu:
            self.set_font("DejaVu", style, size)
        else:
            self.set_font("Helvetica", style, size)

    def _set_mono_font(self, style="", size=10):
        """Set monospace font."""
        if self.use_dejavu:
            self.set_font("DejaVuMono", style, size)
        else:
            self.set_font("Courier", style, size)

    def header(self):
        """PDF Header."""
        self._set_font("B", 10)
        self.set_text_color(100, 100, 100)
        self.ln(4)

    def footer(self):
        """PDF Footer with page number."""
        self.set_y(-15)
        self._set_font("", 8)
        self.set_text_color(150, 150, 150)
        self.cell(0, 10, f"Page {self.page_no()}/{{nb}}", align="C")

    def add_question(self, question: dict, solution_code: str, language: str):
        """Add a question and its solution to the PDF."""
        self.add_page()

        # ── Question Number + Title ──
        self._set_font("B", 18)
        self.set_text_color(30, 30, 30)
        title = f"{question['id']}. {question['title']}"
        self.multi_cell(0, 10, title)
        self.ln(2)

        # ── Difficulty Badge ──
        diff = question.get("difficulty", "Unknown")
        if diff == "Easy":
            self.set_text_color(0, 175, 80)
        elif diff == "Medium":
            self.set_text_color(255, 165, 0)
        elif diff == "Hard":
            self.set_text_color(220, 50, 50)
        else:
            self.set_text_color(100, 100, 100)

        self._set_font("B", 11)
        self.cell(0, 7, f"Difficulty: {diff}")
        self.ln(5)

        # ── Tags ──
        tags = question.get("tags", [])
        if tags:
            self._set_font("", 9)
            self.set_text_color(80, 80, 80)
            self.cell(0, 7, f"Tags: {', '.join(tags)}")
            self.ln(5)

        # ── Separator ──
        self.ln(3)
        self.set_draw_color(220, 220, 220)
        self.set_line_width(0.3)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(5)

        # ── Problem Description ──
        self._set_font("B", 13)
        self.set_text_color(30, 30, 30)
        self.cell(0, 8, "Problem Description")
        self.ln(7)

        self._set_font("", 10)
        self.set_text_color(50, 50, 50)
        
        description = html_to_clean_text(question.get("content_html", ""))
        # Write description with word wrapping
        for paragraph in description.split("\n"):
            if not paragraph.strip():
                self.ln(3)
                continue
            # Check if this looks like a header/label (Example, Constraints, etc.)
            if re.match(r"^(Example\s*\d*|Constraints|Input|Output|Explanation|Note|Follow[ -]up)", paragraph.strip(), re.IGNORECASE):
                self._set_font("B", 10)
                self.set_text_color(30, 30, 30)
                self.multi_cell(0, 5.5, paragraph.strip())
                self._set_font("", 10)
                self.set_text_color(50, 50, 50)
            else:
                self.multi_cell(0, 5.5, paragraph.strip())
            self.ln(1)

        # ── Solution Section ──
        self.ln(5)
        self.set_draw_color(220, 220, 220)
        self.set_line_width(0.3)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(5)

        self._set_font("B", 13)
        self.set_text_color(30, 30, 30)
        self.cell(0, 8, f"Solution ({language})")
        self.ln(8)

        # ── Code Block ──
        self._render_code_block(solution_code)

    def _render_code_block(self, code: str):
        """Render a code block with background shading."""
        # Background for code block
        x_start = self.get_x()
        y_start = self.get_y()

        self._set_mono_font("", 9)
        self.set_text_color(40, 40, 40)

        lines = code.split("\n")
        line_height = 4.5
        
        # Calculate total height needed
        total_height = len(lines) * line_height + 10
        
        # Check if we need a new page
        if self.get_y() + total_height > self.h - 25:
            self.add_page()
            y_start = self.get_y()

        # Draw background
        self.set_fill_color(245, 245, 248)
        self.set_draw_color(220, 220, 225)
        
        # Calculate actual width
        code_width = 190
        
        # Draw background rectangle (might span multiple sub-blocks)
        remaining_lines = lines[:]
        
        while remaining_lines:
            y_pos = self.get_y()
            available_height = self.h - 25 - y_pos
            max_lines_on_page = max(1, int(available_height / line_height) - 2)
            
            chunk = remaining_lines[:max_lines_on_page]
            remaining_lines = remaining_lines[max_lines_on_page:]
            
            chunk_height = len(chunk) * line_height + 8
            
            # Draw rounded rect background
            self.set_fill_color(245, 245, 248)
            self.rect(10, self.get_y(), code_width, chunk_height, style="F")
            self.set_draw_color(220, 220, 225)
            self.rect(10, self.get_y(), code_width, chunk_height, style="D")
            
            self.set_y(self.get_y() + 4)
            
            for line in chunk:
                self.set_x(14)
                # Handle long lines - truncate if too long
                safe_line = line.replace("\t", "    ")
                self.cell(0, line_height, safe_line)
                self.ln(line_height)
            
            self.ln(4)
            
            if remaining_lines:
                self.add_page()


def generate_pdf(questions: list):
    """Generate the complete PDF from all saved questions."""
    pdf = LeetCodePDF()
    pdf.alias_nb_pages()

    if not questions:
        pdf.add_page()
        pdf._set_font("", 14)
        pdf.set_text_color(100, 100, 100)
        pdf.cell(0, 20, "No questions added yet.", align="C")
    else:
        for q in questions:
            pdf.add_question(
                question=q["question"],
                solution_code=q["solution"],
                language=q["language"],
            )

    pdf.output(PDF_PATH)


# ─── Routes ─────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/scrape", methods=["POST"])
def scrape():
    """Scrape a LeetCode question by URL."""
    data = request.get_json()
    url = data.get("url", "").strip()

    if not url:
        return jsonify({"error": "URL is required"}), 400

    try:
        slug = extract_slug(url)
        question = scrape_leetcode(slug)
        return jsonify({"success": True, "question": question})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except requests.RequestException as e:
        return jsonify({"error": f"Network error: {str(e)}"}), 500
    except Exception as e:
        return jsonify({"error": f"Unexpected error: {str(e)}"}), 500


@app.route("/api/add", methods=["POST"])
def add_question():
    """Add a question + solution and regenerate the PDF."""
    data = request.get_json()
    question = data.get("question")
    solution = data.get("solution", "").strip()
    language = data.get("language", "python")

    if not question:
        return jsonify({"error": "Question data is required"}), 400
    if not solution:
        return jsonify({"error": "Solution code is required"}), 400

    questions = load_questions()

    # Check if question already exists (by slug), update if so
    existing_idx = None
    for i, q in enumerate(questions):
        if q["question"]["slug"] == question["slug"]:
            existing_idx = i
            break

    entry = {
        "question": question,
        "solution": solution,
        "language": language,
    }

    if existing_idx is not None:
        questions[existing_idx] = entry
    else:
        questions.append(entry)

    save_questions(questions)
    generate_pdf(questions)

    return jsonify({
        "success": True,
        "message": f"Question '{question['title']}' added. PDF updated.",
        "total": len(questions),
    })


@app.route("/api/questions", methods=["GET"])
def list_questions():
    """List all saved questions."""
    questions = load_questions()
    summaries = []
    for q in questions:
        summaries.append({
            "id": q["question"]["id"],
            "title": q["question"]["title"],
            "difficulty": q["question"]["difficulty"],
            "language": q["language"],
            "slug": q["question"]["slug"],
        })
    return jsonify({"questions": summaries, "total": len(summaries)})


@app.route("/api/delete/<slug>", methods=["DELETE"])
def delete_question(slug):
    """Delete a question by slug and regenerate PDF."""
    questions = load_questions()
    questions = [q for q in questions if q["question"]["slug"] != slug]
    save_questions(questions)
    generate_pdf(questions)
    return jsonify({"success": True, "total": len(questions)})


@app.route("/api/download", methods=["GET"])
def download_pdf():
    """Download the generated PDF."""
    if not os.path.exists(PDF_PATH):
        questions = load_questions()
        generate_pdf(questions)
    return send_file(PDF_PATH, as_attachment=True, download_name="leetcode_solutions.pdf")


# ─── Main ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app.run(debug=True, port=5000)

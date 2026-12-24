"""PDF curriculum ingestion, chapter parsing, and MongoDB synchronization for Pyrex.

Supports BOTH:
1. Multi-PDF module directory: `backend/content/modules/*.pdf` (one PDF per module, e.g.
   `module_01_introduction_to_python.pdf`, `module_02_python_fundamentals.pdf`, ...).
   Uploading a new module PDF adds or updates that module alongside existing modules.
2. Single combined curriculum PDF: `backend/content/curriculum.pdf` (or `PYREX_CURRICULUM_PDF_PATH`).

CLI usage:
    python curriculum_pdf.py ingest [path/to/module.pdf]
    python curriculum_pdf.py sync
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import sys
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from pymongo.database import Database

from database import get_next_sequence
from models import (
    CurriculumChapterDoc,
    CurriculumDocumentDoc,
    LessonDoc,
    ModuleDoc,
    StudySectionDoc,
)

BACKEND_DIR = Path(__file__).resolve().parent
CONTENT_DIR = BACKEND_DIR / "content"
MODULES_PDF_DIR = CONTENT_DIR / "modules"
DEFAULT_PDF_PATH = CONTENT_DIR / "curriculum.pdf"

CHAPTER_THEMES = ["#FF9600", "#1CB0F6", "#58CC02", "#CE82FF", "#F43F5E", "#14B8A6"]
CHAPTER_DIFFICULTIES = ["Beginner", "Beginner+", "Intermediate", "Advanced", "Expert"]
CHAPTER_BADGES = [
    "Fundamentals Star",
    "Flow Sovereign",
    "Vault Architect",
    "Grand Interpreter",
    "Arcane Master",
    "Mythic Coder",
]

# Built-in baseline syllabus notes (used ONLY if no PDFs exist in backend/content/modules/ or curriculum.pdf).
# Contains study concepts & code notes—NO hardcoded quiz questions.
DEFAULT_SYLLABUS_CHAPTERS: list[dict[str, Any]] = [
    {
        "order_index": 1,
        "slug": "python-fundamentals",
        "title": "Level 1: Python Fundamentals",
        "subtitle": "Output, Variables, Data Types, Operators & Conditionals",
        "description": "Core Python building blocks: print(), variables, data types, arithmetic & comparison operators, and if/elif/else branching.",
        "difficulty": "Beginner",
        "badge_title": "Fundamentals Star",
        "theme_color": "#FF9600",
        "topics": [
            "Printing output with print()",
            "Variables and basic data types (int, float, str, bool)",
            "Arithmetic operators (+, -, *, /, //, %, **) and expressions",
            "Comparison and logical operators (==, !=, <, >=, and, or, not)",
            "Conditional statements (if, elif, else) and indentation",
        ],
        "raw_text": (
            "Chapter 1: Python Fundamentals.\n"
            "Python prints text and values to the console using print(). Strings are enclosed in single or double quotes. "
            "Variables store values using the assignment operator =, such as score = 50 or hero = 'Pip'. "
            "Core data types include int (whole numbers), float (decimals), str (text), and bool (True or False). "
            "Arithmetic operators include addition (+), subtraction (-), multiplication (*), true division (/), "
            "floor division (//) which drops decimals, modulus (%) which returns the remainder, and exponentiation (**). "
            "Strings can be concatenated with + and repeated with *. len() returns the number of characters in a string. "
            "Conditional statements use if, elif, and else with a colon and 4-space indentation to run branches based on boolean conditions."
        ),
        "code_examples": [
            'print("Hello, Pyrex!")',
            "xp = 50\nxp = xp + 25\nprint(xp)",
            "print(19 // 4)",
            "print(17 % 5)",
            'level = 5\nif level >= 5:\n    print("Unlocked!")\nelse:\n    print("Locked")',
        ],
        "key_terms": [
            "print",
            "variable",
            "int",
            "float",
            "str",
            "bool",
            "floor division",
            "modulus",
            "exponentiation",
            "if",
            "elif",
            "else",
            "indentation",
        ],
    },
    {
        "order_index": 2,
        "slug": "control-flow",
        "title": "Level 2: Control Flow",
        "subtitle": "For Loops, range(), While Loops, Break/Continue & Patterns",
        "description": "Control program execution using for loops, range(), while loops, break, continue, and nested loops.",
        "difficulty": "Beginner+",
        "badge_title": "Flow Sovereign",
        "theme_color": "#1CB0F6",
        "topics": [
            "for loops and range(start, stop, step)",
            "while loops and loop termination conditions",
            "break and continue loop control statements",
            "Accumulators and running totals in loops",
            "Nested loops and ASCII pattern printing",
        ],
        "raw_text": (
            "Chapter 2: Control Flow.\n"
            "A for loop iterates over a sequence or range(). range(start, stop, step) generates numbers starting at start "
            "and stopping before stop (stop is exclusive). A while loop repeats as long as its condition evaluates to True; "
            "the loop variable must be updated to avoid infinite loops. "
            "The break statement immediately exits the nearest enclosing loop, while continue skips the rest of the current "
            "iteration and moves to the next iteration. "
            "Loops often update an accumulator variable (such as total += n) or use nested loops to print rows and columns or triangle patterns."
        ),
        "code_examples": [
            "for i in range(1, 4):\n    print(i)",
            "total = 0\nfor n in range(1, 6):\n    total += n\nprint(total)",
            "for n in range(1, 6):\n    if n == 3:\n        continue\n    print(n)",
            "for r in range(1, 4):\n    print('*' * r)",
        ],
        "key_terms": [
            "for",
            "range",
            "while",
            "break",
            "continue",
            "accumulator",
            "nested loop",
            "iteration",
        ],
    },
    {
        "order_index": 3,
        "slug": "data-structures",
        "title": "Level 3: Data Structures",
        "subtitle": "Lists, Slicing, Tuples, Dictionaries, Sets & Comprehensions",
        "description": "Organize and transform collections using lists, indexing, slicing, tuples, sets, dictionaries, and comprehensions.",
        "difficulty": "Intermediate",
        "badge_title": "Vault Architect",
        "theme_color": "#58CC02",
        "topics": [
            "Lists: indexing, negative indexing, slicing, append, pop, sort",
            "Tuples: immutable ordered sequences and unpacking",
            "Sets: unordered unique elements and deduplication",
            "Dictionaries: key-value lookup, .get(), .items(), updating",
            "List comprehensions for filtering and transforming sequences",
        ],
        "raw_text": (
            "Chapter 3: Data Structures.\n"
            "Lists are mutable, ordered collections defined with square brackets []. Positive indices start at 0, "
            "and negative indices like -1 refer to elements from the end. Slicing seq[start:stop:step] extracts a sublist; "
            "seq[::-1] reverses a sequence. Common list methods include append(), pop(), insert(), and sort(). "
            "Tuples use parentheses () and are immutable once created. "
            "Sets use curly braces {} or set() and automatically store only unique elements, removing duplicates. "
            "Dictionaries map unique keys to values ({'hp': 100}); dict.get(key, default) safely retrieves a value without raising KeyError. "
            "List comprehensions such as [x * 2 for x in nums if x > 0] build transformed lists concisely."
        ),
        "code_examples": [
            "items = [10, 20, 30, 40]\nprint(items[1:3])",
            "nums = [1, 2, 2, 3, 3]\nprint(len(set(nums)))",
            'hero = {"hp": 100, "mp": 40}\nprint(hero.get("mana", 0))',
            "squares = [x * x for x in range(1, 5)]\nprint(squares)",
        ],
        "key_terms": [
            "list",
            "indexing",
            "slicing",
            "append",
            "tuple",
            "immutable",
            "set",
            "dictionary",
            "get",
            "list comprehension",
        ],
    },
    {
        "order_index": 4,
        "slug": "functions-and-oop",
        "title": "Level 4: Functions & OOP",
        "subtitle": "Functions, Scope, Recursion, Classes, Methods & Objects",
        "description": "Write modular Python with def, parameters, return values, default arguments, recursion, and object-oriented classes.",
        "difficulty": "Advanced",
        "badge_title": "Grand Interpreter",
        "theme_color": "#CE82FF",
        "topics": [
            "Defining functions with def, parameters, and return",
            "Default parameter values and local vs outer scope",
            "Recursion: base cases and recursive calls",
            "Classes, __init__ constructors, self, attributes, and methods",
            "Object instantiation and inheritance basics",
        ],
        "raw_text": (
            "Chapter 4: Functions and Object-Oriented Programming.\n"
            "Functions are defined with the def keyword, accept parameters, and return a result using return "
            "(functions without an explicit return statement return None). Default arguments provide fallback values when omitted. "
            "Recursion occurs when a function calls itself to solve smaller subproblems until reaching a base case that stops recursion. "
            "Object-Oriented Programming defines blueprints with class. The __init__(self, ...) method initializes instance attributes "
            "when an object is created, and self refers to the current object instance inside methods."
        ),
        "code_examples": [
            "def boost(x, bonus=10):\n    return x + bonus\nprint(boost(25))",
            "def fact(n):\n    return 1 if n <= 1 else n * fact(n - 1)\nprint(fact(4))",
            'class Hero:\n    def __init__(self, name, hp):\n        self.name = name\n        self.hp = hp\n    def heal(self, amt):\n        self.hp += amt\nh = Hero("Pip", 80)\nh.heal(20)\nprint(h.hp)',
        ],
        "key_terms": [
            "def",
            "return",
            "None",
            "default parameter",
            "recursion",
            "base case",
            "class",
            "__init__",
            "self",
            "method",
            "object",
        ],
    },
]


def get_configured_pdf_path() -> Path:
    """Return the configured single curriculum PDF path (defaults to backend/content/curriculum.pdf)."""
    custom = os.getenv("PYREX_CURRICULUM_PDF_PATH", "").strip()
    if custom:
        return Path(custom)
    return DEFAULT_PDF_PATH


def get_modules_pdf_dir() -> Path:
    """Return the directory storing per-module PDFs (defaults to backend/content/modules)."""
    custom = os.getenv("PYREX_MODULES_PDF_DIR", "").strip()
    if custom:
        return Path(custom)
    return MODULES_PDF_DIR


def get_source_pdfs_dir() -> Path:
    """Return the directory holding the original designed source module PDFs for student preview."""
    return get_modules_pdf_dir().parent / "source_pdfs"


def list_module_pdf_files() -> list[Path]:
    """Return sorted list of .pdf files inside backend/content/modules/."""
    mod_dir = get_modules_pdf_dir()
    if not mod_dir.exists() or not mod_dir.is_dir():
        return []
    return sorted(
        [p for p in mod_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"],
        key=lambda p: p.name.lower(),
    )


def _slugify(text: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:60] or fallback


def _extract_code_examples(text: str) -> list[str]:
    """Extract plausible Python code snippets from chapter text."""
    lines = text.splitlines()
    snippets: list[str] = []
    current: list[str] = []
    code_line_re = re.compile(
        r"^\s*(print\(|def |class |for |while |if |elif |else:|return\b|[a-zA-Z_]\w*\s*=|>>>|\.\.\.)"
    )

    def flush() -> None:
        if current:
            cleaned = "\n".join(
                re.sub(r"^(>>>|\.\.\.)\s?", "", ln).rstrip() for ln in current
            ).strip()
            # Filter out stray headers like ">>>" alone
            if cleaned and len(cleaned) >= 6 and any(c.isalnum() for c in cleaned):
                snippets.append(cleaned)
            current.clear()

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped == ">>>":
            flush()
            continue
        if code_line_re.match(line) or (current and (line.startswith("    ") or line.startswith("\t"))):
            current.append(line)
        else:
            flush()
    flush()

    unique: list[str] = []
    seen: set[str] = set()
    for s in snippets:
        if s not in seen:
            seen.add(s)
            unique.append(s)
    return unique[:15]


def _extract_topics(text: str, chapter_title: str) -> list[str]:
    """Extract numbered section headings first, falling back to bullet subtopics."""
    section_topics: list[str] = []
    bullet_topics: list[str] = []
    seen: set[str] = set()
    skip_titles = {
        "learning objectives",
        "practice questions",
        "predict the output",
        "knowledge check: multiple choice quiz",
        "backup questions: second chance",
        "module assessment and completion",
        "answer keys and solutions",
        "key terms",
        "guided hands-on activities",
        "mini assignment: my first python profile",
    }

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or len(line) < 4 or len(line) > 95:
            continue
        m_sec = re.match(r"^(\d{1,2})\s+([A-Za-z][A-Za-z0-9\s,&/()\-?:']{3,65})$", line)
        m_sub = re.match(r"^(?:\d+\.\d+\.?|[-•*▪●])\s+(.+)$", line)
        if m_sec:
            candidate = m_sec.group(2).strip(" :-.")
            target_list = section_topics
        elif m_sub:
            candidate = m_sub.group(1).strip(" :-.")
            target_list = bullet_topics
        else:
            continue

        norm = candidate.lower()
        if (
            norm
            and norm != chapter_title.lower()
            and norm not in skip_titles
            and norm not in seen
            and len(candidate) >= 4
            and not norm.startswith(("activity ", "by the end", "mini assignment", "in your own words"))
            and not re.match(r"^(who created|in which year|which |write any|name three|what does|what is the )", norm)
        ):
            seen.add(norm)
            target_list.append(candidate)

    topics = section_topics if len(section_topics) >= 2 else (section_topics + bullet_topics)
    if not topics:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) > 20]
        for s in sentences[:4]:
            short = s[:72].rstrip(" ,;.")
            if short:
                topics.append(short)
    return topics[:10]


def _extract_key_term_definitions(text: str) -> list[dict[str, str]]:
    """Extract Term -> Definition pairs from a 'Key Terms' section if present."""
    m = re.search(r"(?:^|\n)\s*(?:\d+\s+)?Key Terms\s*\n(.+?)(?:\n\s*Module\s+\d+\s+Complete|\Z)", text, re.DOTALL | re.IGNORECASE)
    if not m:
        return []
    block = m.group(1).strip()
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    pairs: list[dict[str, str]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        # Format 1: "Term: Definition"
        if ":" in line and len(line.split(":", 1)[0]) <= 35:
            t, d = line.split(":", 1)
            if t.strip() and len(d.strip()) >= 8:
                pairs.append({"term": t.strip(), "definition": d.strip()})
                i += 1
                continue
        # Format 2: Short heading line followed by definition sentence(s)
        if len(line) <= 32 and not line.endswith(".") and i + 1 < len(lines):
            term = line
            desc_parts: list[str] = []
            j = i + 1
            while j < len(lines):
                nxt = lines[j]
                if len(nxt) <= 32 and not nxt.endswith(".") and desc_parts:
                    break
                desc_parts.append(nxt)
                j += 1
                if nxt.endswith("."):
                    break
            definition = " ".join(desc_parts).strip()
            if definition and len(definition) >= 10:
                pairs.append({"term": term, "definition": definition})
                i = j
                continue
        i += 1
    return pairs[:20]


def _extract_key_terms(text: str) -> list[str]:
    """Extract Python/programming concepts mentioned in the chapter text."""
    vocabulary = [
        "programming",
        "programming language",
        "python",
        "source code",
        "interpreter",
        "syntax",
        "output",
        "print",
        "variable",
        "variables",
        "int",
        "float",
        "str",
        "string",
        "bool",
        "boolean",
        "operator",
        "operators",
        "floor division",
        "modulus",
        "exponentiation",
        "if",
        "elif",
        "else",
        "conditional",
        "indentation",
        "for",
        "while",
        "range",
        "loop",
        "loops",
        "break",
        "continue",
        "nested",
        "list",
        "lists",
        "slicing",
        "indexing",
        "tuple",
        "tuples",
        "set",
        "sets",
        "dictionary",
        "dictionaries",
        "dict",
        "comprehension",
        "function",
        "functions",
        "def",
        "return",
        "parameter",
        "argument",
        "lambda",
        "recursion",
        "scope",
        "class",
        "object",
        "method",
        "__init__",
        "self",
        "inheritance",
        "exception",
        "try",
        "except",
        "file",
        "module",
        "import",
    ]
    lower = text.lower()
    found: list[str] = []
    for term in vocabulary:
        if re.search(rf"\b{re.escape(term)}\b", lower):
            found.append(term)
    # Also include terms explicitly listed in Key Terms section
    for pair in _extract_key_term_definitions(text):
        t = pair["term"]
        if t.lower() not in {f.lower() for f in found}:
            found.append(t)
    return found[:30]


def _extract_answer_key(text: str) -> tuple[dict[int, int], dict[int, int]]:
    """Extract Quiz Answer Key (Q1..Q10) and Backup Answer Key (B1..B10)."""
    quiz_key: dict[int, int] = {}
    backup_key: dict[int, int] = {}
    letter_idx = {"a": 0, "b": 1, "c": 2, "d": 3}

    qm_block = re.search(
        r"Quiz answer key(.*?)(?:Backup answer key|Predict the output|\n\s*\d+\s+Key Terms|\Z)",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    if qm_block:
        for qm in re.finditer(r"Q\s*(\d+)\s*[:\-]?\s*([A-Da-d])\b", qm_block.group(1)):
            ans = letter_idx.get(qm.group(2).lower())
            if ans is not None:
                quiz_key[int(qm.group(1))] = ans

    bm_block = re.search(
        r"Backup answer key(.*?)(?:Predict the output|Practice questions|\n\s*\d+\s+Key Terms|\Z)",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    if bm_block:
        for bm in re.finditer(r"B\s*(\d+)\s*[:\-]?\s*([A-Da-d])\b", bm_block.group(1)):
            ans = letter_idx.get(bm.group(2).lower())
            if ans is not None:
                backup_key[int(bm.group(1))] = ans

    return quiz_key, backup_key


def _extract_embedded_questions(text: str) -> list[dict[str, Any]]:
    """Extract Knowledge Check MCQs (Q1..Q10), Backup MCQs (B1..B10 with hints), and Key Terms."""
    questions: list[dict[str, Any]] = []
    letter_map = {"a": 0, "b": 1, "c": 2, "d": 3, "1": 0, "2": 1, "3": 2, "4": 3}
    quiz_key, backup_key = _extract_answer_key(text)

    # Pattern 1: Vertical MCQs with inline Answer: X
    vert_pattern = re.compile(
        r"(?:^|\n)\s*(?:Q(?:uestion)?\s*(\d+)[\).:\-]|(\d+)[\).])\s*(.+?)\n"
        r"\s*[Aa][\).]\s*(.+?)\n"
        r"\s*[Bb][\).]\s*(.+?)\n"
        r"\s*[Cc][\).]\s*(.+?)\n"
        r"\s*[Dd][\).]\s*(.+?)\n"
        r"(?:\s*(?:Answer|Ans|Correct)\s*[:\-]\s*([A-Da-d1-4]))?",
        re.DOTALL,
    )
    seen_prompts: set[str] = set()
    for m in vert_pattern.finditer(text):
        qnum = int(m.group(1) or m.group(2) or 0)
        prompt = " ".join(m.group(3).split())
        choices = [" ".join(m.group(i).split()) for i in range(4, 8)]
        ans_raw = (m.group(8) or "").strip().lower()
        correct_idx = letter_map.get(ans_raw) if ans_raw else quiz_key.get(qnum)
        if prompt and all(choices) and correct_idx is not None and prompt.lower() not in seen_prompts:
            seen_prompts.add(prompt.lower())
            questions.append(
                {
                    "prompt": prompt,
                    "choices": choices,
                    "correct_choice_index": correct_idx,
                }
            )

    # Pattern 2: Knowledge Check MCQs (horizontal/2-column A/B/C/D) matched with Quiz Answer Key
    kc_match = re.search(
        r"(?:Knowledge Check[^\n]*|Multiple Choice Quiz[^\n]*)(.*?)(?:\n\s*\d+\s+Backup Questions|\n\s*\d+\s+Mini Assignment|\n\s*\d+\s+Module Assessment|\n\s*Quiz answer key|\Z)",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    if kc_match and quiz_key:
        kc_block = kc_match.group(1)
        q_chunks = re.split(r"(?=(?:^|\n)\s*\d{1,2}\s+[A-Z])", kc_block)
        for chunk in q_chunks:
            chunk = chunk.strip()
            hm = re.match(r"^(\d{1,2})\s+(.+?)\n(.+)$", chunk, re.DOTALL)
            if not hm:
                continue
            qnum = int(hm.group(1))
            if qnum not in quiz_key:
                continue
            # Separate prompt (and optional code lines) from A/B/C/D options
            body_lines = chunk.splitlines()
            opt_start = next(
                (i for i, ln in enumerate(body_lines) if re.match(r"^\s*A[\).:\s]+", ln)),
                None,
            )
            if opt_start is None:
                continue
            prompt_lines = [re.sub(r"^\s*\d{1,2}\s+", "", body_lines[0])] + body_lines[1:opt_start]
            prompt = "\n".join(ln.rstrip() for ln in prompt_lines if ln.strip()).strip()
            opt_text = " ".join(ln.strip() for ln in body_lines[opt_start:])
            om = re.match(
                r"^A[\).:\s]+(.+?)\s+B[\).:\s]+(.+?)\s+C[\).:\s]+(.+?)\s+D[\).:\s]+(.+?)$",
                opt_text,
            )
            if not om:
                continue
            choices = [om.group(i).strip() for i in range(1, 5)]
            if prompt and all(choices) and prompt.lower() not in seen_prompts:
                seen_prompts.add(prompt.lower())
                questions.append(
                    {
                        "prompt": prompt,
                        "choices": choices,
                        "correct_choice_index": quiz_key[qnum],
                    }
                )

    # Pattern 3: Backup Questions (B1..B10 with hints) matched with Backup Answer Key
    bk_match = re.search(
        r"Backup multiple choice(.*?)(?:Backup challenge|\n\s*\d+\s+Mini Assignment|\n\s*\d+\s+Module Assessment|\Z)",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    if bk_match and backup_key:
        bk_block = bk_match.group(1)
        b_chunks = re.split(r"(?=(?:^|\n)\s*B(\d{1,2})\s+)", bk_block)
        for chunk in b_chunks:
            chunk = chunk.strip()
            hm = re.match(r"^B(\d{1,2})\s+(.+)$", chunk, re.DOTALL)
            if not hm:
                continue
            bnum = int(hm.group(1))
            if bnum not in backup_key:
                continue
            hint = ""
            hint_m = re.search(r"(?:^|\n)\s*Hint:\s*(.+)$", chunk, re.IGNORECASE | re.MULTILINE)
            if hint_m:
                hint = hint_m.group(1).strip()
                chunk = chunk[: hint_m.start()].strip()
            body_lines = chunk.splitlines()
            opt_start = next(
                (i for i, ln in enumerate(body_lines) if re.match(r"^\s*A[\).:\s]+", ln)),
                None,
            )
            if opt_start is None:
                continue
            prompt_lines = [re.sub(r"^\s*B\d{1,2}\s+", "", body_lines[0])] + body_lines[1:opt_start]
            prompt = "\n".join(ln.rstrip() for ln in prompt_lines if ln.strip()).strip()
            opt_text = " ".join(ln.strip() for ln in body_lines[opt_start:])
            om = re.match(
                r"^A[\).:\s]+(.+?)\s+B[\).:\s]+(.+?)\s+C[\).:\s]+(.+?)\s+D[\).:\s]+(.+?)$",
                opt_text,
            )
            if not om:
                continue
            choices = [om.group(i).strip() for i in range(1, 5)]
            if prompt and all(choices) and prompt.lower() not in seen_prompts:
                seen_prompts.add(prompt.lower())
                questions.append(
                    {
                        "prompt": prompt,
                        "choices": choices,
                        "correct_choice_index": backup_key[bnum],
                        "hint": hint,
                    }
                )

    for pair in _extract_key_term_definitions(text):
        questions.append(
            {
                "kind": "key_term",
                "term": pair["term"],
                "definition": pair["definition"],
            }
        )

    return questions[:80]


def _detect_single_module_header(page1_text: str, source_filename: str) -> tuple[int, str, str] | None:
    """Detect if a PDF is a standalone single-module study guide (e.g. 'MODULE 01 / Introduction to Python')."""
    m = re.search(r"\bMODULE\s+0?(\d+)\b", page1_text, re.IGNORECASE)
    if not m:
        # Also detect filename like module_01_introduction_to_python.pdf
        fm = re.search(r"module[_\-\s]*0?(\d+)", source_filename, re.IGNORECASE)
        if not fm:
            return None
        mod_num = int(fm.group(1))
    else:
        mod_num = int(m.group(1))

    # Extract module title right after "MODULE 01" or from header/filename
    lines = [ln.strip() for ln in page1_text.splitlines() if ln.strip()]
    title_parts: list[str] = []
    found_marker = False
    for ln in lines[:12]:
        if re.fullmatch(r"MODULE\s+0?\d+", ln, re.IGNORECASE):
            found_marker = True
            continue
        if found_marker:
            if (
                len(ln) > 55
                or re.search(r"(BEGINNER|INTERMEDIATE|ADVANCED|THEORY|ESTIMATED|Start your|This module)", ln, re.IGNORECASE)
            ):
                break
            title_parts.append(ln)
            if len(" ".join(title_parts)) >= 14 and len(title_parts) >= 2:
                break

    raw_title = " ".join(title_parts).strip()
    if not raw_title:
        # Try clean filename stem
        stem = Path(source_filename).stem
        cleaned = re.sub(r"^module[_\-\s]*\d+[_\-\s]*", "", stem, flags=re.IGNORECASE).replace("_", " ").replace("-", " ").strip()
        raw_title = cleaned.title() if cleaned else f"Module {mod_num}"

    full_title = f"Module {mod_num:02d}: {raw_title}"

    # Detect difficulty level from cover
    diff = CHAPTER_DIFFICULTIES[min(mod_num - 1, len(CHAPTER_DIFFICULTIES) - 1)]
    if re.search(r"\bADVANCED\s+LEVEL\b|\bLEVEL\s*\n\s*Advanced\b", page1_text, re.IGNORECASE):
        diff = "Advanced"
    elif re.search(r"\bINTERMEDIATE\s+LEVEL\b|\bLEVEL\s*\n\s*Intermediate\b", page1_text, re.IGNORECASE):
        diff = "Intermediate"
    elif re.search(r"\bBEGINNER\s+LEVEL\b|\bLEVEL\s*\n\s*Beginner\b", page1_text, re.IGNORECASE):
        diff = "Beginner"

    return mod_num, full_title, diff


def _strip_footer_and_quiz_keys(text: str) -> str:
    """Remove 'Module XX Complete' teasers (which mention next module's topics) and Answer Keys."""
    cleaned = re.split(r"\n\s*Module\s+\d+\s+Complete\b", text, maxsplit=1, flags=re.IGNORECASE)[0]
    cleaned = re.split(r"\n\s*Quiz Answer Key\b", cleaned, maxsplit=1, flags=re.IGNORECASE)[0]
    return cleaned.strip()


def _extract_learning_objectives(text: str) -> list[str]:
    """Extract bullet objectives from a 'Learning Objectives' section."""
    m = re.search(
        r"(?:^|\n)\s*(?:\d+\s+)?Learning Objectives\s*\n(.*?)(?:\n\s*\d+\s+[A-Z]|\Z)",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    if not m:
        return []
    objectives: list[str] = []
    for raw_ln in m.group(1).splitlines():
        ln = re.sub(r"^[-•*▪●☐☑✓]\s*", "", raw_ln.strip())
        if not ln or ln.lower().startswith("by the end of this module"):
            continue
        if len(ln) >= 12:
            objectives.append(ln)
    return objectives[:10]


def _extract_study_sections(text: str, chapter_title: str) -> list[StudySectionDoc]:
    """Parse numbered instructional study sections (excluding quiz/answer-key sections)."""
    stop_sections = {
        "practice questions",
        "predict the output",
        "knowledge check: multiple choice quiz",
        "backup questions: second chance",
        "module assessment and completion",
        "answer keys and solutions",
        "key terms",
    }
    skip_sections = {
        "learning objectives",
        "guided hands-on activities",
        "mini assignment: my first python profile",
    }

    # Split text into numbered section blocks: "\n2 What Is Programming?" or "\n3 range()" or "\n5 break and continue"
    section_re = re.compile(r"(?m)^\s*(\d{1,2})\s+([A-Za-z][A-Za-z0-9\s,&/()\-?:']{3,65})\s*$")
    matches = list(section_re.finditer(text))
    sections: list[StudySectionDoc] = []

    if matches:
        for idx, m in enumerate(matches):
            sec_num = int(m.group(1))
            sec_title = m.group(2).strip()
            norm = sec_title.lower()
            if norm in stop_sections or norm.startswith(("knowledge check", "practice questions", "predict the output", "backup questions", "module assessment", "answer keys")):
                break
            if norm in skip_sections or norm.startswith(("mini assignment", "guided hands-on")):
                continue
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            chunk = text[start:end].strip()
            # Remove repeating page headers like "PYTHON LEARNING WEBSITE / MODULE 01"
            chunk_lines = [
                ln for ln in chunk.splitlines()
                if not re.match(r"^\s*PYTHON LEARNING WEBSITE\s*/\s*MODULE\s+\d+", ln, re.IGNORECASE)
            ]
            clean_chunk = "\n".join(chunk_lines).strip()
            if len(clean_chunk) < 20:
                continue

            code_examples = _extract_code_examples(clean_chunk)
            bullets: list[str] = []
            body_lines: list[str] = []
            for ln in chunk_lines:
                s = ln.strip()
                if not s:
                    continue
                if re.match(r"^[-•*▪●]\s+", s):
                    bullets.append(re.sub(r"^[-•*▪●]\s+", "", s))
                elif not any(s in ce.splitlines() for ce in code_examples) and s.upper() != "OUTPUT" and not s.endswith(".py"):
                    body_lines.append(s)

            body = " ".join(body_lines).strip()
            sections.append(
                StudySectionDoc(
                    number=sec_num,
                    title=sec_title,
                    body=body[:1200],
                    bullets=bullets[:8],
                    code_examples=code_examples[:4],
                )
            )

    if not sections:
        # Fallback for PDFs without numbered headings: create a clean overview section
        clean_prose = _strip_footer_and_quiz_keys(text)
        sections.append(
            StudySectionDoc(
                number=1,
                title=chapter_title,
                body=re.sub(r"\s+", " ", clean_prose).strip()[:1400],
                bullets=[],
                code_examples=_extract_code_examples(clean_prose)[:4],
            )
        )

    return sections[:12]


def _build_chapter_doc(
    *,
    order_index: int,
    title: str,
    raw_text: str,
    page_start: int,
    page_end: int,
    difficulty: str | None = None,
    used_slugs: set[str] | None = None,
    source_pdf_filename: str = "",
) -> CurriculumChapterDoc:
    study_text = _strip_footer_and_quiz_keys(raw_text)
    topics = _extract_topics(study_text, title)
    learning_objectives = _extract_learning_objectives(study_text)
    study_sections = _extract_study_sections(study_text, title)
    key_term_defs = _extract_key_term_definitions(raw_text)
    code_examples = _extract_code_examples(study_text)
    key_terms = _extract_key_terms(study_text)
    extracted_qs = _extract_embedded_questions(raw_text)

    base_slug = _slugify(title, f"chapter-{order_index}")
    slug = base_slug
    if used_slugs is not None:
        suffix = 2
        while slug in used_slugs:
            slug = f"{base_slug}-{suffix}"
            suffix += 1
        used_slugs.add(slug)

    subtitle = " • ".join(topics[:3]) if topics else f"Pages {page_start}–{page_end}"
    if len(subtitle) > 110:
        subtitle = subtitle[:107] + "..."

    prose = re.sub(r"\s+", " ", study_text).strip()
    m_intro = re.search(r"(This module[^.]+\.(?:\s+[^.]+\.)?)", prose)
    if m_intro:
        desc = m_intro.group(1).strip()
    else:
        desc = prose[:220].rstrip(" ,;") + ("..." if len(prose) > 220 else "")

    return CurriculumChapterDoc(
        order_index=order_index,
        slug=slug,
        title=title[:85],
        subtitle=subtitle,
        description=desc[:260],
        difficulty=difficulty or CHAPTER_DIFFICULTIES[min(order_index - 1, len(CHAPTER_DIFFICULTIES) - 1)],
        badge_title=CHAPTER_BADGES[(order_index - 1) % len(CHAPTER_BADGES)],
        theme_color=CHAPTER_THEMES[(order_index - 1) % len(CHAPTER_THEMES)],
        topics=topics,
        learning_objectives=learning_objectives,
        study_sections=study_sections,
        key_term_definitions=key_term_defs,
        raw_text=study_text[:30000],
        code_examples=code_examples,
        key_terms=key_terms,
        extracted_questions=extracted_qs,
        source_pdf_filename=source_pdf_filename,
        page_start=page_start,
        page_end=page_end,
    )


def _split_pages_into_chapters(pages: list[tuple[int, str]]) -> list[dict[str, Any]]:
    """Split a multi-chapter combined PDF into logical chapters/modules."""
    heading_re = re.compile(
        r"^\s*(?:(?:chapter|module|unit|level|section|part)\s*(\d+)\s*[:\-–.]?\s*(.*)|"
        r"(\d+)\.\s+([A-Z][A-Za-z0-9\s,&/()\-]{3,65}))\s*$",
        re.IGNORECASE,
    )

    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for page_num, page_text in pages:
        for line in page_text.splitlines():
            stripped = line.strip()
            m = heading_re.match(stripped) if stripped and len(stripped) <= 95 else None
            if m:
                if m.group(1):
                    title_tail = (m.group(2) or "").strip()
                    heading_title = (
                        f"Chapter {m.group(1)}: {title_tail}"
                        if title_tail
                        else f"Chapter {m.group(1)}"
                    )
                else:
                    heading_title = f"Chapter {m.group(3)}: {m.group(4).strip()}"

                if current is not None and len(current["lines"]) >= 3:
                    sections.append(current)
                    current = None
                if current is None:
                    current = {
                        "title": heading_title,
                        "page_start": page_num,
                        "page_end": page_num,
                        "lines": [stripped],
                    }
                    continue

            if current is None:
                current = {
                    "title": "Chapter 1: Core Concepts",
                    "page_start": page_num,
                    "page_end": page_num,
                    "lines": [],
                }
            current["page_end"] = page_num
            current["lines"].append(line)

    if current is not None and any(ln.strip() for ln in current["lines"]):
        sections.append(current)

    if len(sections) == 1 and len(pages) >= 4:
        chunk_count = min(4, len(pages))
        per_chunk = max(1, (len(pages) + chunk_count - 1) // chunk_count)
        sections = []
        for idx in range(0, len(pages), per_chunk):
            group = pages[idx : idx + per_chunk]
            first_nonempty = next(
                (ln.strip() for _, txt in group for ln in txt.splitlines() if len(ln.strip()) > 3),
                f"Module {len(sections) + 1}",
            )
            title = (
                first_nonempty[:64]
                if len(first_nonempty) <= 64
                else f"Chapter {len(sections) + 1}: {first_nonempty[:48]}"
            )
            sections.append(
                {
                    "title": title,
                    "page_start": group[0][0],
                    "page_end": group[-1][0],
                    "lines": [txt for _, txt in group],
                }
            )

    merged: list[dict[str, Any]] = []
    for sec in sections:
        body = "\n".join(sec["lines"]).strip()
        if not body:
            continue
        if merged and len(body) < 80:
            merged[-1]["lines"].extend(sec["lines"])
            merged[-1]["page_end"] = sec["page_end"]
        else:
            merged.append(sec)

    return merged[:12]


def parse_pdf_bytes(pdf_bytes: bytes, source_filename: str = "curriculum.pdf") -> CurriculumDocumentDoc:
    """Parse raw PDF bytes (either single-module guide or combined multi-chapter PDF)."""
    if not pdf_bytes:
        raise ValueError("Uploaded PDF file is empty.")

    content_hash = hashlib.sha256(pdf_bytes).hexdigest()
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages: list[tuple[int, str]] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            pages.append((idx, txt))

    if not pages:
        raise ValueError(
            "Could not extract readable text from the PDF. Please ensure the PDF contains selectable text."
        )

    # Check if this PDF is a single standalone Module guide (e.g., MODULE 01: Introduction to Python)
    single_mod = _detect_single_module_header(pages[0][1], source_filename)
    # Only treat as single-module if it doesn't contain multiple distinct MODULE/CHAPTER numbers
    distinct_modules = set(
        re.findall(r"(?:^|\n)\s*(?:MODULE|CHAPTER)\s+0?(\d+)\b", "\n".join(t for _, t in pages), re.IGNORECASE)
    )
    if single_mod is not None and len(distinct_modules) <= 1:
        mod_num, full_title, diff = single_mod
        full_text = "\n\n".join(txt for _, txt in pages).strip()
        chapter = _build_chapter_doc(
            order_index=mod_num,
            title=full_title,
            raw_text=full_text,
            page_start=1,
            page_end=len(reader.pages),
            difficulty=diff,
            source_pdf_filename=source_filename,
        )
        return CurriculumDocumentDoc(
            id=0,
            source_filename=source_filename,
            source_type="pdf",
            content_hash=content_hash,
            is_active=True,
            page_count=len(reader.pages),
            raw_text_length=len(full_text),
            chapters=[chapter],
        )

    # Multi-chapter combined PDF
    raw_sections = _split_pages_into_chapters(pages)
    if not raw_sections:
        raise ValueError("No curriculum sections could be parsed from the PDF.")

    chapters: list[CurriculumChapterDoc] = []
    used_slugs: set[str] = set()
    total_text_len = 0

    for idx, sec in enumerate(raw_sections, start=1):
        raw_text = "\n".join(sec["lines"]).strip()
        total_text_len += len(raw_text)
        title = sec["title"].strip()
        if not re.match(r"^(level|chapter|module|unit)\s+\d+", title, re.IGNORECASE):
            title = f"Level {idx}: {title}"
        chapters.append(
            _build_chapter_doc(
                order_index=idx,
                title=title,
                raw_text=raw_text,
                page_start=sec["page_start"],
                page_end=sec["page_end"],
                used_slugs=used_slugs,
                source_pdf_filename=source_filename,
            )
        )

    return CurriculumDocumentDoc(
        id=0,
        source_filename=source_filename,
        source_type="pdf",
        content_hash=content_hash,
        is_active=True,
        page_count=len(reader.pages),
        raw_text_length=total_text_len,
        chapters=chapters,
    )


def parse_modules_directory(pdf_files: list[Path]) -> CurriculumDocumentDoc:
    """Parse all module PDFs in `backend/content/modules/` into one combined CurriculumDocumentDoc."""
    hasher = hashlib.sha256()
    chapters: list[CurriculumChapterDoc] = []
    total_pages = 0
    total_len = 0
    filenames: list[str] = []
    used_slugs: set[str] = set()

    parsed_pairs: list[tuple[int, CurriculumChapterDoc]] = []
    for path in pdf_files:
        raw_bytes = path.read_bytes()
        hasher.update(path.name.encode("utf-8"))
        hasher.update(raw_bytes)
        filenames.append(path.name)
        doc = parse_pdf_bytes(raw_bytes, source_filename=path.name)
        total_pages += doc.page_count
        total_len += doc.raw_text_length
        for ch in doc.chapters:
            parsed_pairs.append((ch.order_index, ch))

    # Sort by detected module number, then normalize sequential order_index 1..N cleanly
    parsed_pairs.sort(key=lambda item: item[0])
    for seq_idx, (_, ch) in enumerate(parsed_pairs, start=1):
        slug = ch.slug
        suffix = 2
        while slug in used_slugs:
            slug = f"{ch.slug}-{suffix}"
            suffix += 1
        used_slugs.add(slug)
        ch.order_index = seq_idx
        ch.slug = slug
        ch.theme_color = CHAPTER_THEMES[(seq_idx - 1) % len(CHAPTER_THEMES)]
        ch.badge_title = CHAPTER_BADGES[(seq_idx - 1) % len(CHAPTER_BADGES)]
        chapters.append(ch)

    label = (
        filenames[0]
        if len(filenames) == 1
        else f"{len(filenames)} module PDFs ({', '.join(filenames[:3])}{'...' if len(filenames) > 3 else ''})"
    )

    return CurriculumDocumentDoc(
        id=0,
        source_filename=label,
        source_type="pdf",
        content_hash=hasher.hexdigest(),
        is_active=True,
        page_count=total_pages,
        raw_text_length=total_len,
        chapters=chapters,
    )


def build_default_curriculum_document() -> CurriculumDocumentDoc:
    """Build the default study-notes CurriculumDocumentDoc when no PDF is uploaded yet."""
    chapters = [CurriculumChapterDoc(**ch) for ch in DEFAULT_SYLLABUS_CHAPTERS]
    raw_joined = "\n\n".join(c.raw_text for c in chapters)
    content_hash = hashlib.sha256(raw_joined.encode("utf-8")).hexdigest()
    return CurriculumDocumentDoc(
        id=0,
        source_filename="default_python_syllabus (add PDFs to backend/content/modules/ to replace)",
        source_type="default_syllabus",
        content_hash=content_hash,
        is_active=True,
        page_count=len(chapters),
        raw_text_length=len(raw_joined),
        chapters=chapters,
    )


def _build_lesson_slots_for_chapter(
    module_id: int,
    chapter: CurriculumChapterDoc,
    existing_lessons: list[dict[str, Any]],
    db: Database[dict[str, Any]],
) -> list[LessonDoc]:
    """Create 4 dynamic lesson slots per chapter while preserving existing lesson IDs."""
    topics = chapter.topics or [chapter.title]
    excerpt = chapter.description or re.sub(r"\s+", " ", chapter.raw_text).strip()[:260]

    base_diff = (
        "easy"
        if chapter.order_index == 1
        else "medium"
        if chapter.order_index in (2, 3)
        else "hard"
    )

    slot_specs = [
        {
            "order_index": 1,
            "title": topics[0][:56] if len(topics) >= 1 else f"{chapter.title} Concepts",
            "lesson_type": "quiz",
            "is_milestone": False,
            "topic": topics[0] if len(topics) >= 1 else chapter.title,
            "difficulty": "easy",
            "preferred_question_types": ["mcq", "fill_blank"],
            "xp_reward": 25 + (chapter.order_index - 1) * 5,
            "mascot_tip": f"Study {chapter.title} carefully—every attempt generates a fresh question from your PDF!",
        },
        {
            "order_index": 2,
            "title": topics[1][:56] if len(topics) >= 2 else f"{chapter.title} Tracing & Fill",
            "lesson_type": "output_prediction",
            "is_milestone": False,
            "topic": topics[1] if len(topics) >= 2 else topics[0],
            "difficulty": base_diff,
            "preferred_question_types": ["output_prediction", "fill_blank", "mcq"],
            "xp_reward": 30 + (chapter.order_index - 1) * 5,
            "mascot_tip": "Trace each line carefully before locking in your answer!",
        },
        {
            "order_index": 3,
            "title": topics[2][:56] if len(topics) >= 3 else f"{chapter.title} Debugging Lab",
            "lesson_type": "debugging",
            "is_milestone": False,
            "topic": topics[2] if len(topics) >= 3 else topics[-1],
            "difficulty": "medium" if chapter.order_index <= 2 else "hard",
            "preferred_question_types": ["debugging", "code", "fill_blank"],
            "xp_reward": 35 + (chapter.order_index - 1) * 5,
            "mascot_tip": "Run your Python fix in the sandbox console to verify the exact output!",
        },
        {
            "order_index": 4,
            "title": f"Star Trial: {topics[-1][:44]}",
            "lesson_type": "code",
            "is_milestone": True,
            "topic": topics[-1],
            "difficulty": "medium" if chapter.order_index == 1 else "hard",
            "preferred_question_types": ["code", "debugging", "output_prediction"],
            "xp_reward": 45 + (chapter.order_index - 1) * 10,
            "mascot_tip": f"Conquer this Star Milestone to master {chapter.title}!",
        },
    ]

    existing_by_order = {int(l["order_index"]): l for l in existing_lessons}
    lessons: list[LessonDoc] = []

    for spec in slot_specs:
        prev = existing_by_order.get(spec["order_index"])
        lesson_id = int(prev["id"]) if prev else get_next_sequence(db, "lessons")
        lessons.append(
            LessonDoc(
                id=lesson_id,
                module_id=module_id,
                order_index=spec["order_index"],
                title=spec["title"],
                lesson_type=spec["lesson_type"],
                is_milestone=spec["is_milestone"],
                topic=spec["topic"],
                difficulty=spec["difficulty"],
                preferred_question_types=spec["preferred_question_types"],
                is_dynamic=True,
                concept_intro=excerpt,
                mascot_tip=spec["mascot_tip"],
                prompt=f"Dynamic syllabus challenge on {spec['topic']}.",
                starter_code="",
                expected_output="",
                expected_keywords=[],
                choices=[],
                correct_choice_index=None,
                xp_reward=spec["xp_reward"],
            )
        )

    return lessons


def sync_curriculum_document(
    db: Database[dict[str, Any]],
    doc: CurriculumDocumentDoc,
    *,
    force: bool = False,
) -> CurriculumDocumentDoc:
    """Persist a CurriculumDocumentDoc as active and upsert `modules` while preserving IDs."""
    active_raw = db["curriculum_documents"].find_one({"is_active": True})
    if (
        not force
        and active_raw is not None
        and active_raw.get("content_hash") == doc.content_hash
        and db["modules"].count_documents({}) > 0
    ):
        return CurriculumDocumentDoc.model_validate(active_raw)

    db["curriculum_documents"].update_many({"is_active": True}, {"$set": {"is_active": False}})
    doc.id = get_next_sequence(db, "curriculum_documents")
    doc.is_active = True
    db["curriculum_documents"].insert_one(doc.model_dump())

    existing_modules = {int(m["order_index"]): m for m in db["modules"].find({})}
    new_order_indices: set[int] = set()

    for ch in doc.chapters:
        new_order_indices.add(ch.order_index)
        existing = existing_modules.get(ch.order_index)
        module_id = int(existing["id"]) if existing else get_next_sequence(db, "modules")
        existing_lessons = existing.get("lessons", []) if existing else []

        lessons = _build_lesson_slots_for_chapter(module_id, ch, existing_lessons, db)
        total_xp = sum(l.xp_reward for l in lessons)

        slug = ch.slug
        collision = db["modules"].find_one({"slug": slug, "order_index": {"$ne": ch.order_index}})
        if collision:
            slug = f"{slug}-{ch.order_index}"

        mod = ModuleDoc(
            id=module_id,
            order_index=ch.order_index,
            title=ch.title,
            slug=slug,
            subtitle=ch.subtitle,
            description=ch.description,
            difficulty=ch.difficulty,
            xp_reward=total_xp,
            badge_title=ch.badge_title,
            theme_color=ch.theme_color,
            topics=ch.topics,
            source_document_hash=doc.content_hash,
            lessons=lessons,
        )
        db["modules"].replace_one({"id": module_id}, mod.model_dump(), upsert=True)

    if new_order_indices:
        db["modules"].delete_many({"order_index": {"$nin": list(new_order_indices)}})

    return doc


def ingest_pdf_bytes(
    db: Database[dict[str, Any]],
    pdf_bytes: bytes,
    source_filename: str = "curriculum.pdf",
    *,
    save_to_disk: bool = True,
    force: bool = True,
) -> CurriculumDocumentDoc:
    """Parse PDF bytes, save into modules/ (if single-module) or curriculum.pdf, and sync MongoDB."""
    parsed = parse_pdf_bytes(pdf_bytes, source_filename=source_filename)

    if save_to_disk:
        if len(parsed.chapters) == 1:
            # Save per-module PDF into backend/content/modules/ so multiple module PDFs coexist!
            mod_dir = get_modules_pdf_dir()
            mod_dir.mkdir(parents=True, exist_ok=True)
            ch = parsed.chapters[0]
            safe_name = f"module_{ch.order_index:02d}_{_slugify(ch.title, f'mod-{ch.order_index}')}.pdf"
            (mod_dir / safe_name).write_bytes(pdf_bytes)
            all_pdfs = list_module_pdf_files()
            combined = parse_modules_directory(all_pdfs)
            return sync_curriculum_document(db, combined, force=force)
        else:
            target_pdf = get_configured_pdf_path()
            target_pdf.parent.mkdir(parents=True, exist_ok=True)
            target_pdf.write_bytes(pdf_bytes)

    return sync_curriculum_document(db, parsed, force=force)


def ensure_curriculum_synced(db: Database[dict[str, Any]], *, force: bool = False) -> CurriculumDocumentDoc:
    """Sync active curriculum: prefers backend/content/modules/*.pdf, then curriculum.pdf, else baseline."""
    module_pdfs = list_module_pdf_files()
    if module_pdfs:
        combined = parse_modules_directory(module_pdfs)
        return sync_curriculum_document(db, combined, force=force)

    pdf_path = get_configured_pdf_path()
    if pdf_path.exists() and pdf_path.is_file():
        pdf_bytes = pdf_path.read_bytes()
        parsed = parse_pdf_bytes(pdf_bytes, source_filename=pdf_path.name)
        return sync_curriculum_document(db, parsed, force=force)

    existing_pdf = db["curriculum_documents"].find_one({"is_active": True, "source_type": "pdf"})
    if existing_pdf and db["modules"].count_documents({}) > 0 and not force:
        return CurriculumDocumentDoc.model_validate(existing_pdf)

    default_doc = build_default_curriculum_document()
    return sync_curriculum_document(db, default_doc, force=force)


def resolve_chapter_pdf_path(
    chapter: CurriculumChapterDoc,
    curr_doc: CurriculumDocumentDoc | None = None,
) -> Path | None:
    """Resolve the actual on-disk PDF file backing a given curriculum chapter/module.

    Prefers the original designed source module PDF in `backend/content/source_pdfs/`
    when present so learners preview the exact original study guide PDF, falling back
    to `backend/content/modules/` or `curriculum.pdf`.
    """
    prefix = f"module_{chapter.order_index:02d}_"

    # 1. Original designed source PDFs (backend/content/source_pdfs/)
    src_dir = get_source_pdfs_dir()
    if src_dir.exists() and src_dir.is_dir():
        if chapter.source_pdf_filename:
            exact_src = src_dir / Path(chapter.source_pdf_filename).name
            if exact_src.exists() and exact_src.is_file():
                return exact_src
        src_pdfs = sorted(
            [p for p in src_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"],
            key=lambda p: p.name.lower(),
        )
        for p in src_pdfs:
            if p.name.lower().startswith(prefix):
                return p
        if 1 <= chapter.order_index <= len(src_pdfs):
            return src_pdfs[chapter.order_index - 1]

    # 2. Parsed per-module PDFs (backend/content/modules/)
    mod_dir = get_modules_pdf_dir()
    if chapter.source_pdf_filename:
        candidate = mod_dir / Path(chapter.source_pdf_filename).name
        if candidate.exists() and candidate.is_file():
            return candidate
        content_cand = CONTENT_DIR / Path(chapter.source_pdf_filename).name
        if content_cand.exists() and content_cand.is_file():
            return content_cand

    module_pdfs = list_module_pdf_files()
    if module_pdfs:
        for p in module_pdfs:
            if p.name.lower().startswith(prefix):
                return p
        if 1 <= chapter.order_index <= len(module_pdfs):
            return module_pdfs[chapter.order_index - 1]

    # 3. Single combined curriculum PDF fallback
    cfg_pdf = get_configured_pdf_path()
    if cfg_pdf.exists() and cfg_pdf.is_file():
        return cfg_pdf
    if curr_doc and curr_doc.source_type == "pdf" and DEFAULT_PDF_PATH.exists():
        return DEFAULT_PDF_PATH
    return None


def get_active_curriculum_document(db: Database[dict[str, Any]]) -> CurriculumDocumentDoc:
    """Return the active CurriculumDocumentDoc, syncing if none exists."""
    raw = db["curriculum_documents"].find_one({"is_active": True})
    if raw is not None:
        return CurriculumDocumentDoc.model_validate(raw)
    return ensure_curriculum_synced(db)


if __name__ == "__main__":
    from database import close_db, connect_db

    args = sys.argv[1:]
    if not args or args[0] not in ("ingest", "reload", "sync"):
        print("Usage: python curriculum_pdf.py [sync | ingest path/to/module.pdf]")
        sys.exit(1)

    database = connect_db()
    try:
        if args[0] in ("sync", "reload") or len(args) == 1:
            synced = ensure_curriculum_synced(database, force=True)
        else:
            target_path = Path(args[1])
            if not target_path.exists():
                print(f"PDF not found at: {target_path}")
                sys.exit(1)
            synced = ingest_pdf_bytes(
                database,
                target_path.read_bytes(),
                source_filename=target_path.name,
                save_to_disk=True,
                force=True,
            )
        print(
            f"Synced '{synced.source_filename}' ({synced.page_count} pages, "
            f"{len(synced.chapters)} module(s), hash={synced.content_hash[:10]})."
        )
        for ch in synced.chapters:
            mcqs = [q for q in ch.extracted_questions if q.get("kind") != "key_term"]
            kts = [q for q in ch.extracted_questions if q.get("kind") == "key_term"]
            print(
                f"  [{ch.order_index}] {ch.title} "
                f"({len(ch.topics)} topics, {len(ch.code_examples)} code snippets, "
                f"{len(mcqs)} MCQs, {len(kts)} key terms)"
            )
    finally:
        close_db()

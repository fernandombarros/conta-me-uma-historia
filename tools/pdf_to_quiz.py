"""Converte o PDF "Consegues acertar?" de uma história num questionário para quiz.html.

Uso:
    python pdf_to_quiz.py questionario.pdf slug
    python pdf_to_quiz.py questionario.pdf slug A,B,D,C,...

Gera assets/books/<slug>.quiz.js -> window.QUIZ = { slug, questions: [...] }

O PDF não indica as respostas certas. Quando se publica com tools/add_story.py, as respostas vêm
da linha "Respostas:" do .txt. Se se correr este script à mão sem as respostas, cada pergunta sai
com "answer": null e é preciso preencher à mão o índice da opção certa (0 = A, 1 = B, ...).
"""

import json
import re
import sys
from pathlib import Path

import fitz  # PyMuPDF

ROOT = Path(__file__).resolve().parent.parent
NUMBER = re.compile(r"^\d+/\d+$")
OPTION = re.compile(r"^([A-H])\.\s*(.*)$")
LETTERS = "ABCDEFGH"


def parse(pdf_path):
    """Lê o PDF e devolve a lista de perguntas, cada uma com as suas opções (sem resposta)."""
    lines = []
    for page in fitz.open(str(pdf_path)):
        for line in page.get_text().splitlines():
            line = re.sub(r"\s+", " ", line).strip()
            if line:
                lines.append(line)

    # Dois formatos: com "1/10" antes de cada pergunta, ou só a pergunta (a acabar em "?").
    # Às vezes a opção A vem sem a letra; linhas que começam em minúscula continuam a anterior.
    questions = []
    current = None
    mode = None  # "q" = a ler a pergunta, "opt" = a ler opções

    def start(text=""):
        nonlocal current, mode
        current = {"question": text, "options": [], "answer": None}
        questions.append(current)
        mode = "q"

    for line in lines:
        if NUMBER.match(line):
            start()
            continue
        m = OPTION.match(line)
        if m and current is not None:
            current["options"].append(m.group(2))
            mode = "opt"
        elif current is None or (mode == "opt" and len(current["options"]) >= 2 and not line[:1].islower()):
            start(line)
        elif mode == "q":
            if current["question"].endswith("?"):
                current["options"].append(line)      # opção A sem a letra
                mode = "opt"
            else:
                current["question"] = f"{current['question']} {line}".strip()
        else:
            current["options"][-1] += " " + line

    # Linhas soltas (dicas como "Pensa em quem…") ficam como "perguntas" sem opções.
    return [q for q in questions if q["options"]]


def build(pdf_path, slug, answers=None):
    """Questionário pronto a gravar. `answers` = lista com o índice da opção certa de cada pergunta
    (0 = A, 1 = B, ...). Se alguma coisa não bater certo, levanta ValueError com uma frase clara."""
    questions = parse(pdf_path)
    if not questions:
        raise ValueError("não encontrei nenhuma pergunta no PDF do questionário")

    for n, q in enumerate(questions, 1):
        if len(q["options"]) < 2:
            raise ValueError(f"não consegui ler as opções da pergunta {n} do questionário")

    if answers is not None:
        if len(answers) != len(questions):
            raise ValueError(f"o questionário tem {len(questions)} perguntas, "
                             f'mas a linha "Respostas:" tem {len(answers)} letras')
        for n, (q, a) in enumerate(zip(questions, answers), 1):
            if a >= len(q["options"]):
                letter = LETTERS[a] if 0 <= a < len(LETTERS) else a
                raise ValueError(f'a resposta {letter} da pergunta {n} não existe '
                                 f"(a pergunta só tem {len(q['options'])} opções)")
            q["answer"] = a

    return {"slug": slug, "questions": questions}


def save(quiz):
    """Grava assets/books/<slug>.quiz.js e devolve o caminho."""
    out = ROOT / "assets" / "books" / f"{quiz['slug']}.quiz.js"
    out.parent.mkdir(parents=True, exist_ok=True)
    js = "window.QUIZ = " + json.dumps(quiz, ensure_ascii=False, indent=1) + ";\n"
    out.write_text(js, encoding="utf-8")
    return out


def main(pdf_path, slug, answers=None):
    quiz = build(pdf_path, slug, answers)
    save(quiz)
    print(f"{len(quiz['questions'])} perguntas")
    return len(quiz["questions"])


if __name__ == "__main__":
    given = None
    if len(sys.argv) > 3:
        given = [LETTERS.index(letter) for letter in re.findall(r"[A-H]", sys.argv[3].upper())]
    main(sys.argv[1], sys.argv[2], given)

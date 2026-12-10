# CIS-117 Final Project: Vocabulary Quest
# Description: Integrated Tkinter Window GUI using Gemini to generate 10
# vocabulary words, run a 5-question quiz, and save results to SQLite.
# Name: Mitchell Hadeed

import json
import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from tkinter import *
from tkinter import messagebox

from google import genai

DB_FILE = Path(__file__).with_name("vocabulary_quest.db")
DEFAULT_MODEL = "gemini-3.8-flash"


# =============================================================================
# DATABASE FUNCTIONS (SQLite)
# =============================================================================

def initialize_database():
    """Create the SQLite database tables if they do not already exist."""
    with closing(sqlite3.connect(DB_FILE)) as connection:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS study_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    language TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS vocabulary (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    word TEXT NOT NULL,
                    english TEXT NOT NULL,
                    sentence TEXT NOT NULL,
                    sentence_english TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES study_sessions(id)
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS quiz_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    score INTEGER NOT NULL,
                    total INTEGER NOT NULL,
                    completed_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (session_id) REFERENCES study_sessions(id)
                )
            """)


def save_vocabulary(language, topic, words):
    """Store a study session and its 10 words, returning the new session ID."""
    with closing(sqlite3.connect(DB_FILE)) as connection:
        with connection:
            cursor = connection.execute(
                "INSERT INTO study_sessions (language, topic) VALUES (?, ?)",
                (language, topic),
            )
            session_id = cursor.lastrowid
            connection.executemany("""
                INSERT INTO vocabulary
                (session_id, word, english, sentence, sentence_english)
                VALUES (?, ?, ?, ?, ?)
            """, [
                (session_id, w["word"], w["english"], w["sentence"], w["sentence_english"])
                for w in words
            ])
    return session_id


def save_score(session_id, score, total):
    """Save a completed quiz score for the current study session."""
    with closing(sqlite3.connect(DB_FILE)) as connection:
        with connection:
            connection.execute("""
                INSERT INTO quiz_results (session_id, score, total)
                VALUES (?, ?, ?)
            """, (session_id, score, total))


def review_history():
    """Return saved sessions, vocabulary words, and quiz scores as text."""
    sections = []
    with closing(sqlite3.connect(DB_FILE)) as connection:
        sessions = connection.execute("""
            SELECT id, language, topic, created_at
            FROM study_sessions ORDER BY id DESC
        """).fetchall()
        for session_id, language, topic, created_at in sessions:
            sections.append(f"Session {session_id} | {language} | {topic} | {created_at}")
            words = connection.execute("""
                SELECT word, english, sentence, sentence_english
                FROM vocabulary WHERE session_id = ? ORDER BY id
            """, (session_id,)).fetchall()
            for word, english, sentence, sentence_english in words:
                sections.append(f"  {word} = {english}")
                sections.append(f"     {sentence} — {sentence_english}")
            results = connection.execute("""
                SELECT score, total, completed_at FROM quiz_results
                WHERE session_id = ? ORDER BY id
            """, (session_id,)).fetchall()
            for score, total, completed_at in results:
                sections.append(f"  Quiz: {score}/{total} ({completed_at})")
            if not results:
                sections.append("  Quiz: not taken yet")
            sections.append("")
    return "\n".join(sections) if sections else "No saved sessions yet."


# =============================================================================
# GEMINI API FUNCTIONS
# =============================================================================

def ask_gemini(api_key, model, prompt):
    """Send a prompt to Gemini and parse its JSON response."""
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config={"response_mime_type": "application/json"},
    )
    if not response.text:
        raise ValueError("Gemini did not return any text.")
    return json.loads(response.text.strip())


def generate_vocabulary(api_key, model, language, topic):
    """Ask Gemini for 10 vocabulary entries and validate the returned list."""
    prompt = f"""
    Create exactly 10 beginner-friendly vocabulary words for learning {language}.
    Topic: {topic}.
    Respond ONLY with a JSON object of this exact shape:
    {{"words": [{{"word": "...", "english": "...",
    "sentence": "...", "sentence_english": "..."}}]}}
    For every entry, supply the word in {language}, its English translation,
    an example sentence in {language} using the word, and the English translation
    of that sentence. Use 10 distinct words, with no empty values.
    """
    result = ask_gemini(api_key, model, prompt)
    words = result.get("words") if isinstance(result, dict) else None
    required = ("word", "english", "sentence", "sentence_english")

    if not isinstance(words, list) or len(words) != 10:
        raise ValueError("Gemini did not provide exactly 10 vocabulary words. Try again.")
    if any(not isinstance(item, dict) or any(
        not isinstance(item.get(key), str) or not item[key].strip()
        for key in required) for item in words):
        raise ValueError("Gemini returned incomplete vocabulary information. Try again.")
    if len({item["word"].casefold() for item in words}) != 10:
        raise ValueError("Gemini returned duplicate words. Try again.")
    return words


def generate_quiz(api_key, model, language, words):
    """Ask Gemini for 5 multiple-choice questions based on the 10 words."""
    prompt = f"""
    Make exactly 5 multiple-choice quiz questions for learning {language}.
    Use ONLY these vocabulary words and their definitions:
    {json.dumps(words, ensure_ascii=False)}
    Mix translation questions, fill-in-the-blank sentence questions, and
    word-meaning matching questions.
    Each question must have exactly 4 distinct answer choices and one correct
    choice. Respond ONLY as a JSON object of this exact shape:
    {{"questions": [{{"question": "...", "choices": ["...", "...", "...", "..."],
    "correct_index": 0}}]}}
    correct_index must be an integer from 0 to 3 representing the correct choice.
    Make each question clear and ensure each answer is unambiguously correct.
    """
    result = ask_gemini(api_key, model, prompt)
    questions = result.get("questions") if isinstance(result, dict) else None
    if not isinstance(questions, list) or len(questions) != 5:
        raise ValueError("Gemini did not provide five quiz questions. Try again.")

    for item in questions:
        if not isinstance(item, dict):
            raise ValueError("Gemini returned an invalid quiz question.")
        choices = item.get("choices")
        index = item.get("correct_index")
        if (not isinstance(item.get("question"), str) or
                not item["question"].strip() or
                not isinstance(choices, list) or len(choices) != 4 or
                any(not isinstance(c, str) or not c.strip() for c in choices) or
                len(set(choices)) != 4 or type(index) is not int or
                not 0 <= index < 4):
            raise ValueError("Gemini returned an invalid quiz question. Try again.")
    return questions


# =============================================================================
# GUI INTERFACE (Adapted from Part 4 Starter Window Class)
# =============================================================================

class Window():
    """Main Tkinter GUI class adapted from the Part 4 starter Window."""

    def __init__(self):
        """Set up the window components, quiz controls, and session state."""
        self.words = []
        self.questions = []
        self.current_language = ""
        self.session_id = None
        self.question_number = 0
        self.answers = []

        self.window = Tk()
        self.window.title("Vocabulary Quest")
        self.window.configure(padx=12, pady=12)

        # Row 0: Gemini API Key and Model inputs
        Label(self.window, text="Gemini API key:").grid(row=0, column=0, sticky=W)
        self.api_entry = Entry(self.window, width=28, show="*")
        self.api_entry.insert(0, os.getenv("GEMINI_API_KEY", ""))
        self.api_entry.grid(row=0, column=1, sticky=W, padx=(4, 12), pady=(0, 8))

        Label(self.window, text="Model:").grid(row=0, column=2, sticky=W)
        self.model_entry = Entry(self.window, width=20)
        self.model_entry.insert(0, DEFAULT_MODEL)
        self.model_entry.grid(row=0, column=3, sticky=W, padx=(4, 0), pady=(0, 8))

        # Rows 1-2: Language & Topic inputs (preserving starter attribute names)
        self.my_label = Label(self.window, text="Enter language: ")
        self.my_label.grid(row=1, column=0, sticky=W)
        self.text_entry = Entry(self.window, width=24)
        self.text_entry.grid(row=2, column=0, sticky=W, pady=(2, 8))

        self.topic_label = Label(self.window, text="Enter topic (e.g., Food, Travel): ")
        self.topic_label.grid(row=1, column=1, sticky=W)
        self.topic_entry = Entry(self.window, width=24)
        self.topic_entry.grid(row=2, column=1, sticky=W, pady=(2, 8))

        # Row 3: SUBMIT button (wired to handle_click) + Quiz & History buttons
        btn_frame = Frame(self.window)
        btn_frame.grid(row=3, column=0, columnspan=4, sticky=W, pady=(0, 8))

        self.submit_btn = Button(btn_frame, text="SUBMIT", width=10, command=self.handle_click)
        self.submit_btn.grid(row=0, column=0, padx=(0, 8))

        self.quiz_btn = Button(
            btn_frame, text="Take Quiz", width=12, command=self.start_quiz, state=DISABLED
        )
        self.quiz_btn.grid(row=0, column=1, padx=(0, 8))

        self.history_btn = Button(
            btn_frame, text="Review Saved Results", width=20, command=self.show_history
        )
        self.history_btn.grid(row=0, column=2)

        # Row 4: Status message
        self.status_label = Label(
            self.window, text="Enter a language and topic, then click SUBMIT."
        )
        self.status_label.grid(row=4, column=0, columnspan=4, sticky=W, pady=(0, 6))

        # Row 5: Output Text widget (preserving self.output from starter code)
        output_frame = Frame(self.window)
        output_frame.grid(row=5, column=0, columnspan=4, sticky=NSEW)

        scrollbar = Scrollbar(output_frame)
        scrollbar.pack(side=RIGHT, fill=Y)

        self.output = Text(
            output_frame, width=85, height=16, wrap=WORD, yscrollcommand=scrollbar.set
        )
        self.output.pack(side=LEFT, fill=BOTH, expand=True)
        scrollbar.config(command=self.output.yview)

        # Row 6: Interactive Quiz section
        self.quiz_frame = LabelFrame(self.window, text="Quiz", padx=10, pady=8)
        self.quiz_frame.grid(row=6, column=0, columnspan=4, sticky=W + E, pady=(10, 0))

        self.question_label = Label(
            self.quiz_frame, text="Submit a language and topic first to generate vocabulary.",
            wraplength=680, justify=LEFT
        )
        self.question_label.grid(row=0, column=0, sticky=W, pady=(0, 6))

        self.choice = IntVar(value=-1)
        self.radio_buttons = []
        for i in range(4):
            rb = Radiobutton(
                self.quiz_frame, text="", variable=self.choice, value=i,
                state=DISABLED, wraplength=660, justify=LEFT
            )
            rb.grid(row=i + 1, column=0, sticky=W, pady=2)
            self.radio_buttons.append(rb)

        self.next_btn = Button(
            self.quiz_frame, text="Next / Submit Answer", width=18,
            command=self.next_question, state=DISABLED
        )
        self.next_btn.grid(row=5, column=0, sticky=W, pady=(8, 0))

        self.window.mainloop()

    def set_busy(self, is_busy):
        """Disable primary buttons while waiting for Gemini."""
        if is_busy:
            self.submit_btn.config(state=DISABLED)
            self.quiz_btn.config(state=DISABLED)
            self.status_label.config(text="Contacting Gemini...")
        else:
            self.submit_btn.config(state=NORMAL)
            self.quiz_btn.config(state=NORMAL if self.words else DISABLED)

    def reset_quiz_panel(self, message):
        """Clear quiz radio buttons and disable quiz controls."""
        self.choice.set(-1)
        self.next_btn.config(state=DISABLED)
        self.question_label.config(text=message)
        for rb in self.radio_buttons:
            rb.config(text="", state=DISABLED)

    def run_job(self, worker, success):
        """Run a Gemini task on a background thread so the GUI stays responsive."""
        self.set_busy(True)

        def task():
            try:
                value = worker()
            except Exception as error:
                msg = str(error)
                self.window.after(0, lambda: self.job_failed(msg))
            else:
                self.window.after(0, lambda: self.job_succeeded(success, value))

        threading.Thread(target=task, daemon=True).start()

    def job_succeeded(self, success, value):
        """Update the UI after a successful Gemini request."""
        success(value)
        self.set_busy(False)

    def job_failed(self, message):
        """Display an error popup if Gemini or validation fails."""
        self.set_busy(False)
        self.status_label.config(text="Request failed. Check your API key, model, or internet.")
        messagebox.showerror("Vocabulary Quest", message)

    def handle_click(self):
        """Handle SUBMIT click: generate 10 vocabulary words and save to SQLite."""
        language = self.text_entry.get().strip()
        topic = self.topic_entry.get().strip()
        key = self.api_entry.get().strip()
        model = self.model_entry.get().strip()

        if not all([language, topic, key, model]):
            messagebox.showwarning(
                "Missing Information",
                "Please enter your API key, model, language, and topic."
            )
            return

        self.words = []
        self.questions = []
        self.current_language = ""
        self.session_id = None
        self.reset_quiz_panel("Review your vocabulary above, then click Take Quiz.")

        def worker():
            words = generate_vocabulary(key, model, language, topic)
            session_id = save_vocabulary(language, topic, words)
            return words, session_id

        def success(data):
            self.words, self.session_id = data
            self.current_language = language
            self.output.delete("1.0", END)
            self.output.insert(END, f"=== {language.upper()} VOCABULARY ({topic}) ===\n\n")
            for num, word in enumerate(self.words, start=1):
                self.output.insert(
                    END,
                    f"{num}. {word['word']} — {word['english']}\n"
                    f"   Sentence: {word['sentence']}\n"
                    f"   English:  {word['sentence_english']}\n\n",
                )
            self.status_label.config(text="10 words generated and saved! Click Take Quiz when ready.")

        self.run_job(worker, success)

    def start_quiz(self):
        """Generate a 5-question quiz from the current 10 vocabulary words."""
        if not self.words:
            messagebox.showwarning("No Vocabulary", "Submit a language and topic first.")
            return
        key = self.api_entry.get().strip()
        model = self.model_entry.get().strip()
        if not key or not model:
            messagebox.showwarning("Missing Information", "Please enter your API key and model.")
            return

        self.reset_quiz_panel("Generating quiz questions...")
        language = self.current_language or self.text_entry.get().strip()

        def success(questions):
            self.questions = questions
            self.answers = []
            self.question_number = 0
            for rb in self.radio_buttons:
                rb.config(state=NORMAL)
            self.next_btn.config(state=NORMAL)
            self.show_question()
            self.status_label.config(text="Quiz ready! Select an answer and click Next / Submit Answer.")

        self.run_job(lambda: generate_quiz(key, model, language, self.words), success)

    def show_question(self):
        """Display the current multiple-choice question in the Quiz section."""
        q = self.questions[self.question_number]
        self.question_label.config(text=f"Question {self.question_number + 1}/5: {q['question']}")
        self.choice.set(-1)
        for index, option in enumerate(q["choices"]):
            self.radio_buttons[index].config(text=option)

    def next_question(self):
        """Record the selected answer and either advance or score the quiz."""
        selected = self.choice.get()
        if selected == -1:
            messagebox.showwarning("Choose an Answer", "Please select one of the four choices.")
            return

        self.answers.append(selected)
        self.question_number += 1
        if self.question_number < len(self.questions):
            self.show_question()
            return

        # Calculate the final score in Python
        score = sum(
            ans == q["correct_index"]
            for ans, q in zip(self.answers, self.questions)
        )
        try:
            save_score(self.session_id, score, len(self.questions))
        except sqlite3.Error as error:
            messagebox.showerror("Database Error", f"Could not save score: {error}")
            return

        # Display final score and correct answers in self.output
        self.output.delete("1.0", END)
        self.output.insert(END, f"=== QUIZ RESULTS: {score} / {len(self.questions)} ===\n\n")
        for num, (q, ans) in enumerate(zip(self.questions, self.answers), start=1):
            correct = q["correct_index"]
            self.output.insert(
                END,
                f"{num}. {q['question']}\n"
                f"   Your answer:    {q['choices'][ans]}\n"
                f"   Correct answer: {q['choices'][correct]}\n\n",
            )

        self.reset_quiz_panel(f"Quiz complete! Final score: {score}/{len(self.questions)}")
        self.status_label.config(text=f"Quiz complete and saved to SQLite! Score: {score}/{len(self.questions)}")

    def show_history(self):
        """Open a window displaying all saved vocabulary sessions and quiz scores."""
        try:
            history = review_history()
        except sqlite3.Error as error:
            messagebox.showerror("Database Error", str(error))
            return

        history_win = Toplevel(self.window)
        history_win.title("Saved Vocabulary and Quiz Results")
        history_win.geometry("760x520")

        text_box = Text(history_win, wrap=WORD)
        text_box.pack(fill=BOTH, expand=True, padx=10, pady=10)
        text_box.insert(END, history)
        text_box.config(state=DISABLED)


if __name__ == "__main__":
    initialize_database()
    main_window = Window()
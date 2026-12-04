import os
import random
import pymysql
from flask import Flask, jsonify, request, send_from_directory
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()
app = Flask(__name__, static_folder="static")


def get_db():
    return pymysql.connect(host=os.environ["DB_HOST"],
                           port=int(os.environ["DB_PORT"]),
                           user=os.environ["DB_USER"],
                           password=os.environ["DB_PASSWORD"],
                           database=os.environ["DB_NAME"],
                           cursorclass=pymysql.cursors.DictCursor)

def run_query(sql, params=()):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        result = cur.fetchall()
        return result
    finally:
        conn.close()



@app.route("/")
def home():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/login.html")
def login_page():
    return send_from_directory(app.static_folder, "login.html")


@app.route("/play.html")
def play_page():
    return send_from_directory(app.static_folder, "play.html")


@app.route("/leaderboard.html")
def leaderboard_page():
    return send_from_directory(app.static_folder, "leaderboard.html")


@app.route("/api/health")
def health():
    sql = """SELECT DATABASE() AS db, VERSION() AS version,
             (SELECT COUNT(*) FROM Driver) AS drivers,
             (SELECT COUNT(*) FROM Race) AS races,
             (SELECT COUNT(*) FROM Circuit) AS circuits,
             (SELECT COUNT(*) FROM Constructor) AS constructors"""
    return jsonify(run_query(sql)[0])


@app.route("/api/drivers")
def search_drivers():
    name = request.args.get("q", "").strip()
    search = "%" + name + "%"
    sql = """
    SELECT d.driverId, d.forename, d.surname, d.code, d.nationality, d.dateOfBirth,
           COUNT(rr.raceId) AS wins
    FROM Driver d
    LEFT JOIN RaceResult rr ON rr.driverId = d.driverId AND rr.finishPosition = 1
    WHERE d.forename LIKE %s OR d.surname LIKE %s OR CONCAT(d.forename, ' ', d.surname) LIKE %s
    GROUP BY d.driverId, d.forename, d.surname, d.code, d.nationality, d.dateOfBirth
    ORDER BY wins DESC, d.surname
    LIMIT 25
    """
    drivers = run_query(sql, (search, search, search))
    for d in drivers:
        if d["dateOfBirth"]:
            d["dateOfBirth"] = str(d["dateOfBirth"])
    return jsonify(drivers)

@app.route("/api/circuit-kings")
def circuit_kings():
    sql = """
    SELECT c.name AS circuit, d.forename, d.surname, COUNT(*) AS wins
    FROM RaceResult rr
    JOIN Race r ON r.raceId = rr.raceId
    JOIN Circuit c ON c.circuitId = r.circuitId
    JOIN Driver d ON d.driverId = rr.driverId
    WHERE rr.finishPosition = 1
    GROUP BY c.circuitId, c.name, d.driverId, d.forename, d.surname
    HAVING COUNT(*) = 
    (SELECT COUNT(*) FROM RaceResult rr2
    JOIN Race r2 ON r2.raceId = rr2.raceId
    WHERE rr2.finishPosition = 1 AND r2.circuitId = c.circuitId
    GROUP BY rr2.driverId
    ORDER BY COUNT(*) DESC
    LIMIT 1)
    ORDER BY wins DESC, circuit
    LIMIT 15
    """
    return jsonify(run_query(sql))


@app.route("/api/quizzes", methods=["GET"])
def get_quizzes():
    quizzes = run_query("SELECT quizId, title, description, category, eraStartYear, eraEndYear, createdAt "
                        "FROM Quiz WHERE quizType = 'CUSTOM' ORDER BY quizId DESC")
    for q in quizzes:
        if q["createdAt"]:
            q["createdAt"] = str(q["createdAt"])
    return jsonify(quizzes)


@app.route("/api/quizzes", methods=["POST"])
def create_quiz():
    data = request.get_json(force=True)
    title = (data.get("title") or "").strip()
    difficulty = str(data.get("difficulty") or "MIXED").strip().upper()
    start = int_or_none(data.get("eraStartYear"))
    end = int_or_none(data.get("eraEndYear"))

    num_questions = 5
    raw_num = data.get("numQuestions")
    if raw_num is not None and str(raw_num).strip() != "":
        num_questions = int_or_none(raw_num)

    if title == "":
        return jsonify({"error": "Title is required"}), 400
    if difficulty not in ("EASY", "MEDIUM", "HARD", "MIXED"):
        return jsonify({"error": "difficulty must be EASY, MEDIUM, HARD or MIXED"}), 400
    if num_questions != 5 and num_questions != 10:
        return jsonify({"error": "numQuestions must be 5 or 10"}), 400

    gen_start = 1979
    gen_end = 2024
    if start is not None or end is not None:
        if start is None or end is None or start < 1979 or end > 2024 or start > end:
            return jsonify({"error": "Our data starts in 1979. Era years must be between 1979 and 2024, start before end, or leave both empty"}), 400
        gen_start = start
        gen_end = end

    return run_generator(title, data.get("description") or None, None, "CUSTOM",
                         data.get("category") or None, start, end, gen_start, gen_end,
                         num_questions, difficulty)


@app.route("/api/quizzes/<int:quiz_id>", methods=["PUT"])
def update_quiz(quiz_id):
    data = request.get_json(force=True)
    title = (data.get("title") or "").strip()
    if title == "":
        return jsonify({"error": "Title is required"}), 400
    conn = get_db()
    try:
        cur = conn.cursor()
        rows = cur.execute("UPDATE Quiz SET title = %s, description = %s WHERE quizId = %s AND quizType = 'CUSTOM'",
                           (title, data.get("description") or None, quiz_id))
        conn.commit()
    finally:
        conn.close()
    if rows == 0:
        return jsonify({"error": "Quiz not found"}), 404
    return jsonify({"updated": quiz_id})



@app.route("/api/quizzes/<int:quiz_id>", methods=["DELETE"])
def delete_quiz(quiz_id):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("DELETE aa FROM AttemptAnswer aa JOIN QuizAttempt qa ON qa.attemptId = aa.attemptId WHERE qa.quizId = %s", (quiz_id,))
        cur.execute("DELETE FROM QuizAttempt WHERE quizId = %s", (quiz_id,))
        cur.execute("DELETE FROM QuizQuestion WHERE quizId = %s", (quiz_id,))
        rows = cur.execute("DELETE FROM Quiz WHERE quizId = %s AND quizType = 'CUSTOM'", (quiz_id,))
        conn.commit()
    except Exception as e:
        conn.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()

    if rows == 0:
        return jsonify({"error": "Quiz not found"}), 404
    return jsonify({"deleted": quiz_id})


def int_or_none(val):
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def get_names(rows):
    names = []
    for row in rows:
        names.append(row["name"])
    return names


def circuit_king_question(cur, start, end):
    cur.execute("SELECT c.circuitId, c.name FROM Race r JOIN Circuit c ON c.circuitId = r.circuitId "
                "WHERE r.year BETWEEN %s AND %s GROUP BY c.circuitId, c.name ORDER BY RAND() LIMIT 1",
                (start, end))
    circuit = cur.fetchone()
    if circuit is None:
        return None
    sql = """
    SELECT d.driverId, CONCAT(d.forename, ' ', d.surname) AS name, COUNT(*) AS wins
    FROM RaceResult rr
    JOIN Race r ON r.raceId = rr.raceId
    JOIN Circuit c ON c.circuitId = r.circuitId
    JOIN Driver d ON d.driverId = rr.driverId
    WHERE rr.finishPosition = 1 AND c.circuitId = %s AND r.year BETWEEN %s AND %s
    GROUP BY d.driverId, d.forename, d.surname
    HAVING COUNT(*) =
    (SELECT COUNT(*) FROM RaceResult rr2
    JOIN Race r2 ON r2.raceId = rr2.raceId
    WHERE rr2.finishPosition = 1 AND r2.circuitId = %s AND r2.year BETWEEN %s AND %s
    GROUP BY rr2.driverId
    ORDER BY COUNT(*) DESC
    LIMIT 1)
    """
    cur.execute(sql, (circuit["circuitId"], start, end, circuit["circuitId"], start, end))
    rows = cur.fetchall()
    if len(rows) != 1:
        return None

    sql = """
    SELECT CONCAT(d.forename, ' ', d.surname) AS name, COUNT(*) AS wins
    FROM RaceResult rr
    JOIN Race r ON r.raceId = rr.raceId
    JOIN Driver d ON d.driverId = rr.driverId
    WHERE rr.finishPosition = 1 AND r.circuitId = %s AND r.year BETWEEN %s AND %s AND d.driverId != %s
    GROUP BY d.driverId, d.forename, d.surname
    ORDER BY wins DESC
    LIMIT 3
    """
    cur.execute(sql, (circuit["circuitId"], start, end, rows[0]["driverId"]))
    closest = get_names(cur.fetchall())
    return {"key": "circuit_king:%s:%s:%s" % (circuit["circuitId"], start, end),
            "text": "Who has the most wins at %s between %s and %s?" % (circuit["name"], start, end),
            "category": "Circuits", "kind": "driver", "answer": rows[0]["name"], "closest": closest}


def pole_no_win_question(cur, start, end):
    year = random.randint(start, end)
    sql = """
    SELECT d.driverId, CONCAT(d.forename, ' ', d.surname) AS name, COUNT(*) AS poles
    FROM Qualifying q
    JOIN Race r ON r.raceId = q.raceId
    JOIN Driver d ON d.driverId = q.driverId
    WHERE r.year = %s AND q.position = 1
    AND NOT EXISTS (SELECT 1 FROM RaceResult rr
                    JOIN Race r2 ON r2.raceId = rr.raceId
                    WHERE rr.driverId = q.driverId AND r2.year = r.year AND rr.finishPosition = 1)
    GROUP BY d.driverId, d.forename, d.surname
    ORDER BY poles DESC
    LIMIT 2
    """
    cur.execute(sql, (year,))
    rows = cur.fetchall()
    if len(rows) == 0:
        return None
    if len(rows) == 2 and rows[0]["poles"] == rows[1]["poles"]:
        return None

    sql = """
    SELECT CONCAT(d.forename, ' ', d.surname) AS name, COUNT(*) AS poles
    FROM Qualifying q
    JOIN Race r ON r.raceId = q.raceId
    JOIN Driver d ON d.driverId = q.driverId
    WHERE r.year = %s AND q.position = 1 AND d.driverId != %s
    GROUP BY d.driverId, d.forename, d.surname
    ORDER BY poles DESC
    LIMIT 3
    """
    cur.execute(sql, (year, rows[0]["driverId"]))
    closest = get_names(cur.fetchall())
    return {"key": "pole_no_win:%s" % year,
            "text": "Which driver took the most poles in %s without winning a single race?" % year,
            "category": "Qualifying", "kind": "driver", "answer": rows[0]["name"], "closest": closest}


def podium_question(cur, start, end):
    sql = """
    SELECT d.driverId, CONCAT(d.forename, ' ', d.surname) AS name, COUNT(*) AS podiums
    FROM RaceResult rr
    JOIN Race r ON r.raceId = rr.raceId
    JOIN Driver d ON d.driverId = rr.driverId
    WHERE rr.finishPosition <= 3 AND r.year BETWEEN %s AND %s
    GROUP BY d.driverId, d.forename, d.surname
    ORDER BY podiums DESC
    LIMIT 4
    """
    cur.execute(sql, (start, end))
    rows = cur.fetchall()
    if len(rows) == 0:
        return None
    if len(rows) > 1 and rows[0]["podiums"] == rows[1]["podiums"]:
        return None
    return {"key": "most_podiums:%s:%s" % (start, end),
            "text": "Which driver finished on the podium the most times between %s and %s?" % (start, end),
            "category": "Podiums", "kind": "driver", "answer": rows[0]["name"],
            "closest": get_names(rows[1:])}


def constructor_champion_question(cur, start, end):
    year = random.randint(start, end)
    sql = """
    SELECT c.name, cs.position
    FROM ConstructorStanding cs
    JOIN Constructor c ON c.constructorId = cs.constructorId
    WHERE cs.year = %s AND cs.position <= 4
    ORDER BY cs.position
    """
    cur.execute(sql, (year,))
    rows = cur.fetchall()
    if len(rows) == 0 or rows[0]["position"] != 1:
        return None
    return {"key": "constructor_champion:%s" % year,
            "text": "Which team won the constructors' championship in %s?" % year,
            "category": "Constructors", "kind": "team", "answer": rows[0]["name"],
            "closest": get_names(rows[1:])}


def driver_champion_question(cur, start, end):
    year = random.randint(start, end)
    sql = """
    SELECT CONCAT(d.forename, ' ', d.surname) AS name, ds.position
    FROM DriverStanding ds
    JOIN Driver d ON d.driverId = ds.driverId
    WHERE ds.year = %s AND ds.position <= 4
    ORDER BY ds.position
    """
    cur.execute(sql, (year,))
    rows = cur.fetchall()
    if len(rows) == 0 or rows[0]["position"] != 1:
        return None
    return {"key": "driver_champion:%s" % year,
            "text": "Who won the drivers' championship in %s?" % year,
            "category": "Champions", "kind": "driver", "answer": rows[0]["name"],
            "closest": get_names(rows[1:])}


def make_question(cur, type_name, start, end):
    if type_name == "circuit_king":
        return circuit_king_question(cur, start, end)
    elif type_name == "pole_no_win":
        return pole_no_win_question(cur, start, end)
    elif type_name == "most_podiums":
        return podium_question(cur, start, end)
    elif type_name == "constructor_champion":
        return constructor_champion_question(cur, start, end)
    else:
        return driver_champion_question(cur, start, end)


def random_scorers(cur, kind, start, end, scorer_cache):
    if kind not in scorer_cache:
        if kind == "driver":
            sql = """
            SELECT CONCAT(d.forename, ' ', d.surname) AS name
            FROM RaceResult rr
            JOIN Race r ON r.raceId = rr.raceId
            JOIN Driver d ON d.driverId = rr.driverId
            WHERE r.year BETWEEN %s AND %s AND rr.points > 0
            GROUP BY d.driverId, d.forename, d.surname
            """
        else:
            sql = """
            SELECT c.name AS name
            FROM RaceResult rr
            JOIN Race r ON r.raceId = rr.raceId
            JOIN Constructor c ON c.constructorId = rr.constructorId
            WHERE r.year BETWEEN %s AND %s AND rr.points > 0
            GROUP BY c.constructorId, c.name
            """
        cur.execute(sql, (start, end))
        scorer_cache[kind] = get_names(cur.fetchall())
    names = list(scorer_cache[kind])
    random.shuffle(names)
    return names


def choose_wrong(cur, q, level, start, end, scorer_cache):
    if level == "MEDIUM":
        close_count = 2
    elif level == "HARD":
        close_count = 3
    else:
        close_count = 0

    wrong = []
    for name in q["closest"]:
        if len(wrong) < close_count and name != q["answer"] and name not in wrong:
            wrong.append(name)

    if len(wrong) < 3:
        for name in random_scorers(cur, q["kind"], start, end, scorer_cache):
            if len(wrong) < 3 and name != q["answer"] and name not in wrong:
                wrong.append(name)
    return wrong


def make_target_letters(num_questions):
    targets = []
    while len(targets) < num_questions:
        block = ["A", "B", "C", "D"]
        random.shuffle(block)
        for letter in block:
            targets.append(letter)
    return targets[:num_questions]


def pick_letter(targets, letters):
    for i in range(len(targets)):
        letter = targets[i]
        long_run = len(letters) >= 2 and letters[-1] == letter and letters[-2] == letter
        if not long_run:
            targets.pop(i)
            return letter
    return targets.pop(0)


def save_question(cur, quiz_id, position, q, level, start, end, targets, letters, scorer_cache):
    key = q["key"] + ":" + level
    cur.execute("SELECT questionId FROM Question WHERE sourceKey = %s", (key,))
    existing = cur.fetchone()
    if existing is not None:
        cur.execute("INSERT INTO QuizQuestion (quizId, questionId, position) VALUES (%s, %s, %s)",
                    (quiz_id, existing["questionId"], position))
        cur.execute("SELECT label FROM AnswerOption WHERE questionId = %s AND isCorrect = TRUE",
                    (existing["questionId"],))
        stored = cur.fetchone()["label"]
        if stored in targets:
            targets.remove(stored)
        letters.append(stored)
        return True

    wrong = choose_wrong(cur, q, level, start, end, scorer_cache)
    if len(wrong) < 3:
        return False

    correct_letter = pick_letter(targets, letters)
    letters.append(correct_letter)
    random.shuffle(wrong)

    cur.execute("INSERT INTO Question (authorId, text, format, category, difficulty, visibility, sourceKey) "
                "VALUES (NULL, %s, 'TEXT', %s, %s, 'PUBLIC', %s)",
                (q["text"], q["category"], level, key))
    question_id = cur.lastrowid

    option_rows = []
    wrong_index = 0
    for label in ["A", "B", "C", "D"]:
        if label == correct_letter:
            option_text = q["answer"]
            is_correct = True
        else:
            option_text = wrong[wrong_index]
            wrong_index += 1
            is_correct = False
        option_rows.append((question_id, label, option_text, is_correct))
    cur.executemany("INSERT INTO AnswerOption (questionId, label, text, isCorrect) VALUES (%s, %s, %s, %s)",
                    option_rows)

    cur.execute("INSERT INTO QuizQuestion (quizId, questionId, position) VALUES (%s, %s, %s)",
                (quiz_id, question_id, position))
    return True


def fill_quiz(cur, quiz_id, start, end, num_questions, difficulty):
    if difficulty == "EASY":
        pool = ["driver_champion", "constructor_champion", "most_podiums"]
    else:
        pool = ["circuit_king", "pole_no_win", "most_podiums", "constructor_champion", "driver_champion"]

    if len(pool) * 2 < num_questions:
        base_cap = 4
    else:
        base_cap = 2

    type_counts = {}
    fails = {}
    for type_name in pool:
        type_counts[type_name] = 0
        fails[type_name] = 0
    scorer_cache = {}

    targets = make_target_letters(num_questions)
    letters = []
    used_keys = []
    count = 0
    for extra in [0, 1]:
        cap = base_cap + extra
        tries = 0
        for type_name in pool:
            fails[type_name] = 0
        while count < num_questions and tries < 100:
            tries += 1
            open_types = []
            for type_name in pool:
                if type_counts[type_name] < cap and fails[type_name] < 5:
                    open_types.append(type_name)
            if len(open_types) == 0:
                break

            type_name = random.choice(open_types)
            if difficulty == "MIXED":
                level = random.choice(["EASY", "MEDIUM", "HARD"])
            else:
                level = difficulty

            q = make_question(cur, type_name, start, end)
            if q is None:
                fails[type_name] += 1
                continue
            if q["key"] in used_keys:
                continue
            used_keys.append(q["key"])
            if save_question(cur, quiz_id, count + 1, q, level, start, end, targets, letters, scorer_cache):
                count += 1
                type_counts[type_name] += 1
                fails[type_name] = 0
                if type_name == "most_podiums":
                    type_counts[type_name] = 100
            else:
                fails[type_name] += 1
    return count


def run_generator(title, description, owner_id, quiz_type, category, era_start, era_end,
                  gen_start, gen_end, num_questions, difficulty):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
        conn.begin()

        cur.execute("INSERT INTO Quiz (ownerId, title, description, quizType, visibility, category, eraStartYear, eraEndYear) "
                    "VALUES (%s, %s, %s, %s, 'PUBLIC', %s, %s, %s)",
                    (owner_id, title, description, quiz_type, category, era_start, era_end))
        quiz_id = cur.lastrowid

        count = fill_quiz(cur, quiz_id, gen_start, gen_end, num_questions, difficulty)
        if count < 3:
            conn.rollback()
            return jsonify({"error": "Could not build enough questions for that era"}), 400
        conn.commit()
    except Exception as e:
        conn.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()

    return jsonify({"quizId": quiz_id, "questionCount": count}), 201


@app.route("/api/quizzes/generate", methods=["POST"])
def generate_quiz():
    data = request.get_json(force=True)
    title = (data.get("title") or "").strip()
    start = int_or_none(data.get("eraStartYear"))
    end = int_or_none(data.get("eraEndYear"))
    num_questions = int_or_none(data.get("numQuestions"))
    user_id = int_or_none(data.get("userId"))
    difficulty = str(data.get("difficulty") or "MIXED").strip().upper()

    if title == "":
        return jsonify({"error": "Title is required"}), 400
    if start is None or end is None or start < 1979 or end > 2024 or start > end:
        return jsonify({"error": "Era years must be between 1979 and 2024, start before end"}), 400
    if num_questions != 5 and num_questions != 10:
        return jsonify({"error": "numQuestions must be 5 or 10"}), 400
    if difficulty not in ("EASY", "MEDIUM", "HARD", "MIXED"):
        return jsonify({"error": "difficulty must be EASY, MEDIUM, HARD or MIXED"}), 400

    return run_generator(title, "Generated from F1 data, %s to %s" % (start, end), user_id, "SYSTEM",
                         "Generated", start, end, start, end, num_questions, difficulty)


@app.route("/api/quizzes/<int:quiz_id>/play")
def play_quiz(quiz_id):
    quizzes = run_query("SELECT quizId, title FROM Quiz WHERE quizId = %s", (quiz_id,))
    if len(quizzes) == 0:
        return jsonify({"error": "Quiz not found"}), 404

    questions = run_query("SELECT q.questionId, q.text, q.category, q.difficulty "
                          "FROM QuizQuestion qq JOIN Question q ON q.questionId = qq.questionId "
                          "WHERE qq.quizId = %s ORDER BY qq.position", (quiz_id,))
    for q in questions:
        q["options"] = run_query("SELECT label, text FROM AnswerOption WHERE questionId = %s ORDER BY label",
                                 (q["questionId"],))
    return jsonify({"quizId": quiz_id, "title": quizzes[0]["title"], "questions": questions})


@app.route("/api/attempts", methods=["POST"])
def start_attempt():
    data = request.get_json(force=True)
    quiz_id = int_or_none(data.get("quizId"))
    user_id = int_or_none(data.get("userId"))
    if quiz_id is None or user_id is None:
        return jsonify({"error": "quizId and userId are required"}), 400

    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO QuizAttempt (quizId, userId, startedAt) VALUES (%s, %s, NOW())",
                    (quiz_id, user_id))
        attempt_id = cur.lastrowid
        conn.commit()
    except pymysql.err.IntegrityError:
        conn.rollback()
        return jsonify({"error": "Quiz or user not found"}), 400
    finally:
        conn.close()

    return jsonify({"attemptId": attempt_id}), 201


@app.route("/api/attempts/<int:attempt_id>/answer", methods=["POST"])
def answer_question(attempt_id):
    data = request.get_json(force=True)
    question_id = int_or_none(data.get("questionId"))
    selected = data.get("selectedLabel")
    time_taken = int_or_none(data.get("timeTakenMs"))
    if question_id is None or selected is None or time_taken is None or time_taken < 0:
        return jsonify({"error": "questionId, selectedLabel and timeTakenMs are required"}), 400

    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM QuizAttempt qa JOIN QuizQuestion qq ON qq.quizId = qa.quizId "
                    "WHERE qa.attemptId = %s AND qq.questionId = %s", (attempt_id, question_id))
        if cur.fetchone() is None:
            return jsonify({"error": "Question is not part of this attempt"}), 400

        cur.execute("INSERT INTO AttemptAnswer (attemptId, questionId, selectedLabel, timeTakenMs) "
                    "VALUES (%s, %s, %s, %s)", (attempt_id, question_id, selected, time_taken))
        cur.execute("SELECT label FROM AnswerOption WHERE questionId = %s AND isCorrect = TRUE", (question_id,))
        correct_label = cur.fetchone()["label"]
        conn.commit()
    except pymysql.err.IntegrityError as e:
        conn.rollback()
        if e.args[0] == 1062:
            return jsonify({"error": "This question was already answered in this attempt"}), 400
        return jsonify({"error": "Invalid answer option"}), 400
    finally:
        conn.close()

    return jsonify({"correct": selected == correct_label, "correctLabel": correct_label})


@app.route("/api/signup", methods=["POST"])
def signup():
    data = request.get_json(force=True)
    username = (data.get("username") or "").strip()
    email = (data.get("email") or "").strip()
    password = data.get("password") or ""
    if username == "" or email == "" or password == "":
        return jsonify({"error": "username, email and password are required"}), 400

    hashed = generate_password_hash(password)
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO User (username, email, passwordHash) VALUES (%s, %s, %s)",
                    (username, email, hashed))
        user_id = cur.lastrowid
        conn.commit()
    except pymysql.err.IntegrityError as e:
        conn.rollback()
        if "User.email" in e.args[1]:
            return jsonify({"error": "Email is already taken"}), 400
        return jsonify({"error": "Username is already taken"}), 400
    finally:
        conn.close()

    return jsonify({"userId": user_id, "username": username}), 201


@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json(force=True)
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if username == "" or password == "":
        return jsonify({"error": "username and password are required"}), 400

    users = run_query("SELECT userId, username, passwordHash FROM User WHERE username = %s", (username,))
    if len(users) == 0:
        return jsonify({"error": "Wrong username or password"}), 401
    if not check_password_hash(users[0]["passwordHash"], password):
        return jsonify({"error": "Wrong username or password"}), 401
    return jsonify({"userId": users[0]["userId"], "username": users[0]["username"]})


@app.route("/api/attempts/<int:attempt_id>/finish", methods=["POST"])
def finish_attempt(attempt_id):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT completedAt FROM QuizAttempt WHERE attemptId = %s", (attempt_id,))
        attempt = cur.fetchone()
        if attempt is None:
            return jsonify({"error": "Attempt not found"}), 404
        if attempt["completedAt"] is not None:
            return jsonify({"error": "This attempt is already finished"}), 400

        cur.callproc("FinishAttempt", [attempt_id])
        row = cur.fetchone()
        conn.commit()
    except Exception as e:
        conn.rollback()
        return jsonify({"error": "Could not finish attempt: " + str(e)}), 500
    finally:
        conn.close()

    return jsonify({"score": row["score"],
                    "totalQuestions": row["totalQuestions"],
                    "percent": row["percent"],
                    "rank": row["userRank"],
                    "badge": row["badge"],
                    "weakestCategory": row["weakestCategory"],
                    "avgTimeSec": float(row["avgTimeSec"])})


@app.route("/api/leaderboard")
def leaderboard():
    sql = """
    SELECT u.username, COUNT(*) AS quizzesTaken, SUM(qa.score) AS totalScore,
           ROUND(AVG(qa.score * 100 / NULLIF(qa.totalQuestions, 0))) AS avgPercent
    FROM QuizAttempt qa
    JOIN User u ON u.userId = qa.userId
    WHERE qa.completedAt IS NOT NULL
    GROUP BY u.userId, u.username
    ORDER BY totalScore DESC, avgPercent DESC
    LIMIT 20
    """
    rows = run_query(sql)
    place = 1
    for r in rows:
        r["rank"] = place
        r["totalScore"] = int(r["totalScore"])
        if r["avgPercent"] is not None:
            r["avgPercent"] = int(r["avgPercent"])
        place = place + 1
    return jsonify(rows)


@app.route("/api/search")
def search():
    q = request.args.get("q", "").strip()
    kind = request.args.get("type", "all")
    if q == "":
        return jsonify({"error": "q is required"}), 400
    if kind not in ("all", "quiz", "question", "driver", "team"):
        return jsonify({"error": "type must be all, quiz, question, driver or team"}), 400

    like = "%" + q + "%"
    result = {"quizzes": [], "questions": [], "drivers": [], "teams": []}

    if kind == "all" or kind == "quiz":
        sql = """
        SELECT qz.quizId, qz.title, qz.description, qz.category, COUNT(qq.questionId) AS questionCount
        FROM Quiz qz
        LEFT JOIN QuizQuestion qq ON qq.quizId = qz.quizId
        WHERE qz.title LIKE %s OR qz.description LIKE %s OR qz.category LIKE %s
        GROUP BY qz.quizId, qz.title, qz.description, qz.category
        ORDER BY qz.title
        LIMIT 10
        """
        result["quizzes"] = run_query(sql, (like, like, like))

    if kind == "all" or kind == "question":
        sql = """
        SELECT questionId, text, category, difficulty
        FROM Question
        WHERE text LIKE %s OR category LIKE %s
        ORDER BY questionId
        LIMIT 10
        """
        result["questions"] = run_query(sql, (like, like))

    if kind == "all" or kind == "driver":
        sql = """
        SELECT d.driverId, d.forename, d.surname, d.code, d.nationality, COUNT(rr.raceId) AS wins
        FROM Driver d
        LEFT JOIN RaceResult rr ON rr.driverId = d.driverId AND rr.finishPosition = 1
        WHERE d.forename LIKE %s OR d.surname LIKE %s OR d.code LIKE %s OR d.nationality LIKE %s
        GROUP BY d.driverId, d.forename, d.surname, d.code, d.nationality
        ORDER BY wins DESC, d.surname
        LIMIT 10
        """
        result["drivers"] = run_query(sql, (like, like, like, like))

    if kind == "all" or kind == "team":
        sql = """
        SELECT c.constructorId, c.name, c.nationality, COUNT(rr.raceId) AS wins
        FROM Constructor c
        LEFT JOIN RaceResult rr ON rr.constructorId = c.constructorId AND rr.finishPosition = 1
        WHERE c.name LIKE %s OR c.nationality LIKE %s
        GROUP BY c.constructorId, c.name, c.nationality
        ORDER BY wins DESC, c.name
        LIMIT 10
        """
        result["teams"] = run_query(sql, (like, like))

    return jsonify(result)


if __name__ == "__main__":
    app.run(debug=True, port=5000)

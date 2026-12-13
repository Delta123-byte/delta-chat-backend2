from flask import Flask, request, session, redirect, url_for, jsonify
import sqlite3
import os
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash
import uuid

app = Flask(__name__)

app.secret_key = os.environ.get(
    "FLASK_SECRET_KEY",
    "delta-development-key-change-before-deployment"
)

if not app.config["SECRET_KEY"]:
    raise RuntimeError("FLASK_SECRET_KEY environment variable is missing.")

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "None"
app.config["SESSION_COOKIE_SECURE"] = True

CORS(
    app,
    supports_credentials=True
)

DB_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "deltachat.db"
)

def create_tables():
    connection = sqlite3.connect(DB_PATH)

    connection.execute("PRAGMA foreign_keys = ON")

    connection.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            qr_id TEXT UNIQUE
        )
    """)

    columns = [
        row[1] for row in connection.execute(
            "PRAGMA table_info(accounts)"
        ).fetchall()
    ]

    if "email" not in columns:
        connection.execute(
            "ALTER TABLE accounts ADD COLUMN email TEXT"
        )

    if "qr_id" not in columns:
        connection.execute(
            "ALTER TABLE accounts ADD COLUMN qr_id TEXT"
        )

    connection.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_email
        ON accounts(email)
    """)

    connection.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_qr_id
        ON accounts(qr_id)
    """)

    existing_users = connection.execute(
        """
        SELECT id FROM accounts
        WHERE qr_id IS NULL OR qr_id = ''
        """
    ).fetchall()

    for user in existing_users:
        qr_id = str(uuid.uuid4())

        connection.execute(
            """
            UPDATE accounts
            SET qr_id = ?
            WHERE id = ?
            """,
            (qr_id, user[0])
        )

    connection.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            contact_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, contact_id),
            FOREIGN KEY(user_id) REFERENCES accounts(id),
            FOREIGN KEY(contact_id) REFERENCES accounts(id)
        )
    """)

    connection.commit()
    connection.close()

create_tables()

@app.route("/register", methods=["POST"])
def register():

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Invalid JSON data."
        }), 400

    username = data.get("username")
    email = data.get("email")
    password = data.get("password")

    if not all(isinstance(x, str) for x in [username, email, password]):
        return jsonify({
            "success": False,
            "message": "All fields are required."
        }), 400

    username = username.strip()
    email = email.strip().lower()

    if not username or not email or not password:
        return jsonify({
            "success": False,
            "message": "All fields are required."
        }), 400

    if len(username) < 3:
        return jsonify({
            "success": False,
            "message": "Username must have at least 3 characters."
        }), 400

    if len(password) < 8:
        return jsonify({
            "success": False,
            "message": "Password must have at least 8 characters."
        }), 400

    password_hash = generate_password_hash(password)
    qr_id = str(uuid.uuid4())
    
    connection = sqlite3.connect(DB_PATH)

    try:
        connection.execute(
    """
    INSERT INTO accounts (username, email, password_hash, qr_id)
    VALUES (?, ?, ?, ?)
    """,
    (username, email, password_hash, qr_id)
)

        connection.commit()

        return jsonify({
            "success": True,
            "message": "DELTA account created successfully!"
        }), 201

    except sqlite3.IntegrityError:
        return jsonify({
            "success": False,
            "message": "Username or email already exists."
        }), 409

    finally:
        connection.close()
@app.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Invalid JSON data."
        }), 400

    email = data.get("email")
    password = data.get("password")

    if not isinstance(email, str) or not isinstance(password, str):
        return jsonify({
            "success": False,
            "message": "Email and password are required."
        }), 400

    email = email.strip().lower()

    if not email or not password:
        return jsonify({
            "success": False,
            "message": "Email and password are required."
        }), 400

    connection = sqlite3.connect(DB_PATH)

    try:
        user = connection.execute(
            """
            SELECT id, username, email, password_hash
            FROM accounts
            WHERE email = ?
            """,
            (email,)
        ).fetchone()
    finally:
        connection.close()

    if user and check_password_hash(user[3], password):
        session.clear()
        session["user_id"] = user[0]
        session["username"] = user[1]

        return jsonify({
            "success": True,
            "message": "Login successful!",
            "user": {
                "id": user[0],
                "username": user[1],
                "email": user[2]
            }
        }), 200

    return jsonify({
        "success": False,
        "message": "Invalid email or password."
    }), 401
    
@app.route("/dashboard")
def dashboard():

    if "user_id" not in session:
        return redirect(url_for("login"))

    username = session["username"]

    return f"""
    <h2>Welcome to Delta Chat, {username}!</h2>

    <p>You are logged in.</p>

    <p><a href="/inbox">Open inbox</a></p>
    <p><a href="/send">Send a message</a></p>
    <p><a href="/logout">Log out</a></p>
    """
    
@app.route("/logout")
def logout():

    session.clear()

    return redirect(url_for("login"))
    
@app.route("/send", methods=["GET", "POST"])
def send_message():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        receiver_username = request.form.get(
            "receiver",
            ""
        ).strip()

        message = request.form.get("message", "").strip()

        if not receiver_username or not message:
            return "Enter a receiver and a message."

        connection = sqlite3.connect(DB_PATH)

        receiver = connection.execute(
            "SELECT id FROM accounts WHERE username = ?",
            (receiver_username,)
        ).fetchone()

        if receiver is None:
            connection.close()
            return "That receiver does not exist."

        connection.execute(
            """
            INSERT INTO messages (sender_id, receiver_id, message)
            VALUES (?, ?, ?)
            """,
            (session["user_id"], receiver[0], message)
        )

        connection.commit()
        connection.close()

        return "Message sent successfully! <a href='/inbox'>Open inbox</a>"

    return """
    <h2>Send a Message</h2>

    <form method="POST">
        <input name="receiver" placeholder="Receiver username" required>
        <br><br>

        <textarea name="message" placeholder="Type your message" required></textarea>
        <br><br>

        <button type="submit">Send</button>
    </form>

    <p><a href="/dashboard">Back to dashboard</a></p>
    """
@app.route("/api/logout", methods=["POST"])
def api_logout():

    session.clear()

    return jsonify({
        "success": True,
        "message": "Logged out successfully."
    }), 200
    
@app.route("/inbox")
def inbox():

    if "user_id" not in session:
        return redirect(url_for("login"))

    connection = sqlite3.connect(DB_PATH)

    messages = connection.execute(
        """
        SELECT accounts.username, messages.message, messages.created_at
        FROM messages
        JOIN accounts ON messages.sender_id = accounts.id
        WHERE messages.receiver_id = ?
        ORDER BY messages.id DESC
        """,
        (session["user_id"],)
    ).fetchall()

    connection.close()

    html = "<h2>Your Inbox</h2>"

    if not messages:
        html += "<p>You have no messages yet.</p>"

    for sender, message, created_at in messages:
        html += f"""
        <div>
            <p><strong>From:</strong> {sender}</p>
            <p><strong>Message:</strong> {message}</p>
            <p><small>{created_at}</small></p>
            <hr>
        </div>
        """

    html += '<p><a href="/send">Send a message</a></p>'
    html += '<p><a href="/dashboard">Dashboard</a></p>'

    return html

@app.route("/api/inbox", methods=["GET"])
def api_inbox():

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Please login first."
        }), 401

    connection = sqlite3.connect(DB_PATH)

    messages = connection.execute(
        """
        SELECT accounts.username, messages.message, messages.created_at
        FROM messages
        JOIN accounts ON messages.sender_id = accounts.id
        WHERE messages.receiver_id = ?
        ORDER BY messages.id DESC
        """,
        (session["user_id"],)
    ).fetchall()

    connection.close()

    return jsonify({
        "success": True,
        "messages": [
            {
                "sender": sender,
                "message": message,
                "created_at": created_at
            }
            for sender, message, created_at in messages
        ]
    }), 200  
@app.route("/api/conversations/<int:contact_id>", methods=["GET"])
def api_conversation(contact_id):

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Please login first."
        }), 401

    user_id = session["user_id"]

    connection = sqlite3.connect(DB_PATH)

    try:
        contact = connection.execute(
            """
            SELECT 1 FROM contacts
            WHERE user_id = ? AND contact_id = ?
            """,
            (user_id, contact_id)
        ).fetchone()

        if contact is None:
            return jsonify({
                "success": False,
                "message": "Contact not found."
            }), 404

        messages = connection.execute(
            """
            SELECT
                id,
                sender_id,
                receiver_id,
                message,
                created_at
            FROM messages
            WHERE
                (sender_id = ? AND receiver_id = ?)
                OR
                (sender_id = ? AND receiver_id = ?)
            ORDER BY id ASC
            """,
            (user_id, contact_id, contact_id, user_id)
        ).fetchall()

        return jsonify({
            "success": True,
            "messages": [
                {
                    "id": row[0],
                    "sender_id": row[1],
                    "receiver_id": row[2],
                    "message": row[3],
                    "created_at": row[4],
                    "is_mine": row[1] == user_id
                }
                for row in messages
            ]
        }), 200

    finally:
        connection.close() 
@app.route("/api/users", methods=["GET"])
def api_users():

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Please login first."
        }), 401

    connection = sqlite3.connect(DB_PATH)

    users = connection.execute(
        """
        SELECT id, username
        FROM accounts
        WHERE id != ?
        ORDER BY username ASC
        """,
        (session["user_id"],)
    ).fetchall()

    connection.close()

    return jsonify({
        "success": True,
        "users": [
            {
                "id": user[0],
                "username": user[1]
            }
            for user in users
        ]
    }), 200 
@app.route("/api/qr/<qr_id>", methods=["GET"])
def api_qr_lookup(qr_id):

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Please login first."
        }), 401

    connection = sqlite3.connect(DB_PATH)

    try:
        user = connection.execute(
            """
            SELECT id, username, qr_id
            FROM accounts
            WHERE qr_id = ?
            """,
            (qr_id,)
        ).fetchone()

    finally:
        connection.close()

    if user is None:
        return jsonify({
            "success": False,
            "message": "User not found."
        }), 404

    if user[0] == session["user_id"]:
        return jsonify({
            "success": False,
            "message": "This is your own QR code."
        }), 400

    return jsonify({
        "success": True,
        "user": {
            "id": user[0],
            "username": user[1],
            "qr_id": user[2]
        }
    }), 200 

@app.route("/api/my-qr", methods=["GET"])
def api_my_qr():

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Please login first."
        }), 401

    connection = sqlite3.connect(DB_PATH)

    try:
        user = connection.execute(
            """
            SELECT username, qr_id
            FROM accounts
            WHERE id = ?
            """,
            (session["user_id"],)
        ).fetchone()

    finally:
        connection.close()

    if user is None:
        return jsonify({
            "success": False,
            "message": "Account not found."
        }), 404

    return jsonify({
        "success": True,
        "user": {
            "username": user[0],
            "qr_id": user[1]
        }
    }), 200
@app.route("/api/contacts", methods=["GET"])
def api_contacts():

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Please login first."
        }), 401

    connection = sqlite3.connect(DB_PATH)

    try:
        contacts = connection.execute(
            """
            SELECT accounts.id, accounts.username, accounts.qr_id
            FROM contacts
            JOIN accounts
                ON contacts.contact_id = accounts.id
            WHERE contacts.user_id = ?
            ORDER BY accounts.username
            """,
            (session["user_id"],)
        ).fetchall()

    finally:
        connection.close()

    return jsonify({
        "success": True,
        "contacts": [
            {
                "id": contact[0],
                "username": contact[1],
                "qr_id": contact[2]
            }
            for contact in contacts
        ]
    }), 200
@app.route("/api/contacts", methods=["POST"])
def api_add_contact():

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Please login first."
        }), 401

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Invalid JSON data."
        }), 400

    qr_id = data.get("qr_id")

    if not isinstance(qr_id, str) or not qr_id.strip():
        return jsonify({
            "success": False,
            "message": "QR ID is required."
        }), 400

    qr_id = qr_id.strip()

    connection = sqlite3.connect(DB_PATH)

    try:
        user = connection.execute(
            "SELECT id, username FROM accounts WHERE qr_id = ?",
            (qr_id,)
        ).fetchone()

        if user is None:
            return jsonify({
                "success": False,
                "message": "DELTA user not found."
            }), 404

        if user[0] == session["user_id"]:
            return jsonify({
                "success": False,
                "message": "You cannot add yourself."
            }), 400

        connection.execute(
            """
            INSERT INTO contacts (user_id, contact_id)
            VALUES (?, ?)
            """,
            (session["user_id"], user[0])
        )

        connection.commit()

        return jsonify({
            "success": True,
            "message": "Contact added successfully!",
            "contact": {
                "id": user[0],
                "username": user[1]
            }
        }), 201

    except sqlite3.IntegrityError:
        return jsonify({
            "success": False,
            "message": "This contact is already saved."
        }), 409

    finally:
        connection.close()
@app.route("/api/contacts/<int:contact_id>", methods=["DELETE"])
def api_remove_contact(contact_id):

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Please login first."
        }), 401

    connection = sqlite3.connect(DB_PATH)

    try:
        cursor = connection.execute(
            """
            DELETE FROM contacts
            WHERE user_id = ? AND contact_id = ?
            """,
            (session["user_id"], contact_id)
        )

        connection.commit()

        if cursor.rowcount == 0:
            return jsonify({
                "success": False,
                "message": "Contact not found."
            }), 404

        return jsonify({
            "success": True,
            "message": "Contact removed successfully."
        }), 200

    finally:
        connection.close()
                
@app.route("/api/send", methods=["POST"])
def api_send_message():

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Please login first."
        }), 401

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Invalid JSON data."
        }), 400

    receiver_username = data.get("receiver")
    message = data.get("message")

    if not isinstance(receiver_username, str) or not isinstance(message, str):
        return jsonify({
            "success": False,
            "message": "Receiver and message must be text."
        }), 400

    receiver_username = receiver_username.strip()
    message = message.strip()

    if not receiver_username or not message:
        return jsonify({
            "success": False,
            "message": "Receiver and message are required."
        }), 400

    connection = sqlite3.connect(DB_PATH)

    receiver = connection.execute(
        "SELECT id FROM accounts WHERE username = ?",
        (receiver_username,)
    ).fetchone()

    if receiver is None:
        connection.close()

        return jsonify({
            "success": False,
            "message": "Receiver does not exist."
        }), 404

    connection.execute(
        """
        INSERT INTO messages (sender_id, receiver_id, message)
        VALUES (?, ?, ?)
        """,
        (session["user_id"], receiver[0], message)
    )

    connection.commit()
    connection.close()

    return jsonify({
        "success": True,
        "message": "Message sent successfully!"
    }), 201
    
@app.route("/")
def home():
    return redirect(url_for("register"))
    
if __name__ == "__main__":
    print("SERVER HOST:", "0.0.0.0")
    app.run(host="0.0.0.0", port=5000, debug=False)                                                            
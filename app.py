import os
import logging
from logging.handlers import RotatingFileHandler

from flask import Flask, render_template
from dotenv import load_dotenv

load_dotenv()

from extensions import db, bcrypt, login_manager, csrf

UPLOAD_FOLDER = os.path.join('static', 'uploads', 'covers')
ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp'}
MAX_COVER_SIZE = 2 * 1024 * 1024  # 2 MB

def create_app():
    app = Flask(__name__)

    # ── Security: load secret key from environment variable (never hardcoded) ──
    secret_key = os.environ.get('SECRET_KEY')
    if not secret_key:
        raise RuntimeError('SECRET_KEY environment variable must be set!')
    app.config['SECRET_KEY'] = secret_key

    # ── Database ──────────────────────────────────────────────────────────────
    app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
        'DATABASE_URL', 'sqlite:///peminjaman_buku.db'
    )
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

    # ── Session & Cookie Security ─────────────────────────────────────────────
    app.config['SESSION_COOKIE_HTTPONLY'] = True    # Prevent JS access (XSS mitigation)
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'  # CSRF mitigation
    app.config['SESSION_PERMANENT'] = False         # Session expires when browser closes
    app.config['PERMANENT_SESSION_LIFETIME'] = 3600  # 1 hour (for remember_me)
    app.config['WTF_CSRF_TIME_LIMIT'] = 3600
    app.config['TEMPLATES_AUTO_RELOAD'] = True      # Always reload templates from disk

    # ── Initialize Extensions ─────────────────────────────────────────────────
    db.init_app(app)
    bcrypt.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    login_manager.login_view = 'auth.login'
    login_manager.login_message = 'Silakan login untuk mengakses halaman ini.'
    login_manager.login_message_category = 'warning'

    # ── Application Logging ───────────────────────────────────────────────────
    if not os.path.exists('logs'):
        os.makedirs('logs')

    file_handler = RotatingFileHandler('logs/app.log', maxBytes=10_240_000, backupCount=5)
    file_handler.setFormatter(logging.Formatter(
        '%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'
    ))
    file_handler.setLevel(logging.INFO)
    app.logger.addHandler(file_handler)
    app.logger.setLevel(logging.INFO)

    # ── Security Response Headers (OWASP) ────────────────────────────────────
    @app.after_request
    def set_security_headers(response):
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-XSS-Protection'] = '1; mode=block'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        response.headers['Permissions-Policy'] = 'geolocation=(), microphone=(), camera=()'
        return response

    # ── Register Blueprints ───────────────────────────────────────────────────
    from routes.auth import auth_bp
    from routes.admin import admin_bp
    from routes.user import user_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp, url_prefix='/admin')
    app.register_blueprint(user_bp, url_prefix='/user')

    # ── Error Handlers (no sensitive info exposed) ────────────────────────────
    @app.errorhandler(403)
    def forbidden(e):
        return render_template('errors/403.html'), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template('errors/404.html'), 404

    @app.errorhandler(500)
    def internal_error(e):
        db.session.rollback()
        return render_template('errors/500.html'), 500

    # ── Upload folder ─────────────────────────────────────────────────────────
    app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
    app.config['MAX_CONTENT_LENGTH'] = MAX_COVER_SIZE
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)

    # ── Database Init & Default Admin ─────────────────────────────────────────
    with app.app_context():
        db.create_all()
        _migrate_db()   # tambah kolom baru jika belum ada
        _seed_admin()
        _seed_user()
        _seed_books()

    app.logger.info('Perpustakaan Digital started.')
    return app


def _migrate_db():
    """Tambahkan kolom baru ke tabel yang sudah ada jika belum ada (migrasi manual)."""
    from sqlalchemy import text, inspect
    inspector = inspect(db.engine)
    cols = [c['name'] for c in inspector.get_columns('books')]
    if 'cover_image' not in cols:
        with db.engine.connect() as conn:
            conn.execute(text('ALTER TABLE books ADD COLUMN cover_image VARCHAR(255)'))
            conn.commit()

    # Kolom return_requested tidak perlu migrasi (hanya nilai string di kolom status)
    # Kolom borrowings.status sudah ada


def _seed_admin():
    """Create a default admin user if no admin exists."""
    from models import User
    if not User.query.filter_by(role='admin').first():
        admin = User(
            username='admin',
            email=os.environ.get('ADMIN_EMAIL', 'admin@perpustakaan.com'),
            full_name='Administrator',
            role='admin',
            is_active=True
        )
        admin.set_password(os.environ.get('ADMIN_PASSWORD', 'Admin@123'))
        db.session.add(admin)
        db.session.commit()


def _seed_user():
    """Create a default regular user for testing if none exists."""
    from models import User
    if not User.query.filter_by(username='user').first():
        user = User(
            username='user',
            email='user@perpustakaan.com',
            full_name='Pengguna Demo',
            phone='08123456789',
            role='user',
            is_active=True
        )
        user.set_password('User@123')
        db.session.add(user)
        db.session.commit()


def _seed_books():
    """Seed sample books if collection has fewer than 5 books."""
    from models import Book
    if Book.query.count() >= 5:
        return

    sample_books = [
        {'title': 'Algoritma dan Pemrograman',      'author': 'Rinaldi Munir',        'isbn': '978-602-0835-01-1', 'publisher': 'Informatika',      'year': 2021, 'category': 'Teknologi',   'stock': 4, 'total_stock': 4, 'description': 'Dasar algoritma dan pemrograman untuk mahasiswa informatika.'},
        {'title': 'Basis Data',                      'author': 'Stephane Faroult',      'isbn': '978-602-0835-02-2', 'publisher': 'Andi Offset',      'year': 2020, 'category': 'Teknologi',   'stock': 3, 'total_stock': 3, 'description': 'Konsep dan implementasi basis data relasional.'},
        {'title': 'Rekayasa Perangkat Lunak',        'author': 'Roger Pressman',        'isbn': '978-602-0835-03-3', 'publisher': 'McGraw-Hill',      'year': 2022, 'category': 'Teknologi',   'stock': 2, 'total_stock': 3, 'description': 'Prinsip rekayasa perangkat lunak modern.'},
        {'title': 'Jaringan Komputer',               'author': 'Andrew Tanenbaum',      'isbn': '978-602-0835-04-4', 'publisher': 'Pearson',          'year': 2019, 'category': 'Teknologi',   'stock': 3, 'total_stock': 3, 'description': 'Arsitektur dan protokol jaringan komputer.'},
        {'title': 'Kecerdasan Buatan',               'author': 'Stuart Russell',        'isbn': '978-602-0835-05-5', 'publisher': 'Prentice Hall',    'year': 2023, 'category': 'Teknologi',   'stock': 2, 'total_stock': 2, 'description': 'Pengantar kecerdasan buatan dan machine learning.'},
        {'title': 'Matematika Diskrit',              'author': 'Kenneth Rosen',         'isbn': '978-602-0835-06-6', 'publisher': 'McGraw-Hill',      'year': 2020, 'category': 'Matematika',  'stock': 4, 'total_stock': 4, 'description': 'Matematika diskrit untuk ilmu komputer.'},
        {'title': 'Statistika untuk Penelitian',     'author': 'Sugiyono',              'isbn': '978-602-0835-07-7', 'publisher': 'Alfabeta',         'year': 2021, 'category': 'Matematika',  'stock': 5, 'total_stock': 5, 'description': 'Metode statistika dasar dan terapan untuk penelitian.'},
        {'title': 'Pemrograman Web dengan Python',   'author': 'Miguel Grinberg',       'isbn': '978-602-0835-08-8', 'publisher': 'O\'Reilly',        'year': 2022, 'category': 'Teknologi',   'stock': 3, 'total_stock': 3, 'description': 'Flask web development: A practical guide.'},
        {'title': 'Keamanan Sistem Informasi',       'author': 'William Stallings',     'isbn': '978-602-0835-09-9', 'publisher': 'Pearson',          'year': 2022, 'category': 'Keamanan',   'stock': 2, 'total_stock': 2, 'description': 'Prinsip dan praktik keamanan sistem informasi.'},
        {'title': 'Sistem Operasi',                  'author': 'Abraham Silberschatz',  'isbn': '978-602-0835-10-0', 'publisher': 'Wiley',            'year': 2021, 'category': 'Teknologi',   'stock': 3, 'total_stock': 3, 'description': 'Konsep sistem operasi modern.'},
        {'title': 'Pemrograman Berorientasi Objek',  'author': 'Deitel & Deitel',       'isbn': '978-602-0835-11-1', 'publisher': 'Pearson',          'year': 2020, 'category': 'Teknologi',   'stock': 4, 'total_stock': 4, 'description': 'OOP dengan Java dan C++.'},
        {'title': 'Fisika Dasar',                    'author': 'Halliday & Resnick',    'isbn': '978-602-0835-12-2', 'publisher': 'Wiley',            'year': 2019, 'category': 'Sains',       'stock': 3, 'total_stock': 3, 'description': 'Fisika dasar untuk mahasiswa sains dan teknik.'},
        {'title': 'Kimia Dasar',                     'author': 'Raymond Chang',         'isbn': '978-602-0835-13-3', 'publisher': 'McGraw-Hill',      'year': 2020, 'category': 'Sains',       'stock': 2, 'total_stock': 2, 'description': 'Kimia umum untuk mahasiswa.'},
        {'title': 'Pengantar Ekonomi',               'author': 'N. Gregory Mankiw',    'isbn': '978-602-0835-14-4', 'publisher': 'Erlangga',         'year': 2021, 'category': 'Ekonomi',     'stock': 4, 'total_stock': 4, 'description': 'Prinsip-prinsip ekonomi makro dan mikro.'},
        {'title': 'Manajemen Proyek IT',             'author': 'Kathy Schwalbe',        'isbn': '978-602-0835-15-5', 'publisher': 'Cengage',          'year': 2022, 'category': 'Manajemen',   'stock': 3, 'total_stock': 3, 'description': 'Manajemen proyek teknologi informasi.'},
    ]

    from models import Book
    for data in sample_books:
        if not Book.query.filter_by(isbn=data['isbn']).first():
            book = Book(**data)
            db.session.add(book)
    db.session.commit()

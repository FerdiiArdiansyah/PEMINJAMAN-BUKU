from datetime import datetime, timedelta
from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app
from flask_login import login_user, logout_user, login_required, current_user

from models import User, SecurityLog, db
from forms import LoginForm, RegisterForm

auth_bp = Blueprint('auth', __name__)

# ── Brute Force Protection Constants ─────────────────────────────────────────
MAX_LOGIN_ATTEMPTS = 5       # max gagal sebelum diblokir
LOCKOUT_MINUTES    = 15      # durasi blokir dalam menit


def _log(action, details, user_id=None, username=None):
    """Write a security log entry."""
    try:
        entry = SecurityLog(
            user_id=user_id,
            username=username,
            action=action,
            details=details,
            ip_address=request.remote_addr
        )
        db.session.add(entry)
        db.session.commit()
    except Exception:
        db.session.rollback()


def _is_ip_locked(ip):
    """Cek apakah IP ini dikunci karena terlalu banyak gagal login."""
    since = datetime.utcnow() - timedelta(minutes=LOCKOUT_MINUTES)
    fail_count = SecurityLog.query.filter(
        SecurityLog.action == 'LOGIN_FAILED',
        SecurityLog.ip_address == ip,
        SecurityLog.timestamp >= since
    ).count()
    return fail_count >= MAX_LOGIN_ATTEMPTS


def _remaining_lockout(ip):
    """Kembalikan sisa menit blokir."""
    since = datetime.utcnow() - timedelta(minutes=LOCKOUT_MINUTES)
    oldest = SecurityLog.query.filter(
        SecurityLog.action == 'LOGIN_FAILED',
        SecurityLog.ip_address == ip,
        SecurityLog.timestamp >= since
    ).order_by(SecurityLog.timestamp.asc()).first()
    if oldest:
        unlock_at = oldest.timestamp + timedelta(minutes=LOCKOUT_MINUTES)
        remaining = (unlock_at - datetime.utcnow()).seconds // 60 + 1
        return remaining
    return 0


@auth_bp.route('/')
def index():
    # Always render the landing page first.
    # If authenticated, the landing page shows a "Go to Dashboard" button.
    return render_template('index.html')


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('admin.dashboard') if current_user.is_admin() else url_for('user.dashboard'))

    form = LoginForm()

    # ── Brute Force: cek apakah IP dikunci ───────────────────────────────────
    client_ip = request.remote_addr
    if _is_ip_locked(client_ip):
        remaining = _remaining_lockout(client_ip)
        _log('LOGIN_BLOCKED_IP', f'IP {client_ip} diblokir karena terlalu banyak percobaan login gagal')
        flash(f'Terlalu banyak percobaan login gagal. Coba lagi dalam {remaining} menit.', 'danger')
        return render_template('auth/login.html', form=form, locked=True)

    if form.validate_on_submit():
        # ORM query prevents SQL injection (parameterized internally by SQLAlchemy)
        user = User.query.filter_by(username=form.username.data).first()

        if user and user.check_password(form.password.data):
            if not user.is_active:
                _log('LOGIN_BLOCKED', f'Akun dinonaktifkan: {form.username.data}',
                     username=form.username.data)
                flash('Akun Anda telah dinonaktifkan. Hubungi administrator.', 'danger')
                return render_template('auth/login.html', form=form)

            login_user(user, remember=form.remember_me.data)
            _log('LOGIN_SUCCESS', f'Login berhasil dari {request.remote_addr}',
                 user_id=user.id, username=user.username)
            current_app.logger.info(f'User {user.username} login from {request.remote_addr}')

            # Safe open-redirect: only allow relative paths
            next_page = request.args.get('next')
            if next_page and next_page.startswith('/') and not next_page.startswith('//'):
                return redirect(next_page)

            return redirect(url_for('admin.dashboard') if user.is_admin() else url_for('user.dashboard'))
        else:
            _log('LOGIN_FAILED', f'Login gagal untuk: {form.username.data}',
                 username=form.username.data)
            current_app.logger.warning(
                f'Failed login for {form.username.data} from {request.remote_addr}'
            )
            # Generic error message - does not reveal whether username exists
            flash('Username atau password salah.', 'danger')

    return render_template('auth/login.html', form=form)


@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('user.dashboard'))

    form = RegisterForm()
    if form.validate_on_submit():
        if User.query.filter_by(username=form.username.data).first():
            flash('Username sudah digunakan.', 'danger')
            return render_template('auth/register.html', form=form)

        if User.query.filter_by(email=form.email.data).first():
            flash('Email sudah terdaftar.', 'danger')
            return render_template('auth/register.html', form=form)

        user = User(
            username=form.username.data,
            email=form.email.data,
            full_name=form.full_name.data,
            phone=form.phone.data,
            address=form.address.data,
            role='user',
            is_active=True
        )
        user.set_password(form.password.data)  # bcrypt hashing

        db.session.add(user)
        db.session.commit()

        _log('REGISTER', f'User baru terdaftar: {user.username}',
             user_id=user.id, username=user.username)
        flash('Registrasi berhasil! Silakan login.', 'success')
        return redirect(url_for('auth.login'))

    return render_template('auth/register.html', form=form)


@auth_bp.route('/logout')
@login_required
def logout():
    _log('LOGOUT', 'User logout', user_id=current_user.id, username=current_user.username)
    logout_user()
    flash('Anda telah berhasil logout.', 'success')
    return redirect(url_for('auth.login'))

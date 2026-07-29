from functools import wraps
from datetime import datetime
import os
import uuid

from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app, abort
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename

from extensions import db
from models import User, Book, Borrowing, SecurityLog
from forms import BookForm, UserForm, UpdateBorrowingForm

admin_bp = Blueprint('admin', __name__)

ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp'}


def _save_cover(file_storage):
    """Simpan file sampul dengan nama aman (UUID). Return filename atau None."""
    if not file_storage or not file_storage.filename:
        return None
    ext = file_storage.filename.rsplit('.', 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        return None
    # Batas ukuran 2 MB
    file_storage.seek(0, 2)
    size = file_storage.tell()
    file_storage.seek(0)
    if size > 2 * 1024 * 1024:
        return None
    filename = f"{uuid.uuid4().hex}.{ext}"
    save_path = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
    file_storage.save(save_path)
    return filename


def _delete_cover(filename):
    """Hapus file sampul lama dari disk."""
    if filename:
        path = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass


# ── Decorator: Restrict route to admin role only ──────────────────────────────

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for('auth.login'))
        if not current_user.is_admin():
            # Log unauthorized access attempt
            try:
                log = SecurityLog(
                    user_id=current_user.id,
                    username=current_user.username,
                    action='ACCESS_DENIED',
                    details=f'Percobaan akses admin tanpa izin: {request.path}',
                    ip_address=request.remote_addr
                )
                db.session.add(log)
                db.session.commit()
            except Exception:
                db.session.rollback()
            current_app.logger.warning(
                f'Unauthorized admin access by {current_user.username} to {request.path}'
            )
            abort(403)
        return f(*args, **kwargs)
    return decorated_function


def _log(action, details):
    try:
        entry = SecurityLog(
            user_id=current_user.id,
            username=current_user.username,
            action=action,
            details=details,
            ip_address=request.remote_addr
        )
        db.session.add(entry)
        db.session.commit()
    except Exception:
        db.session.rollback()


# ── Dashboard ─────────────────────────────────────────────────────────────────

@admin_bp.route('/dashboard')
@login_required
@admin_required
def dashboard():
    total_books = Book.query.count()
    total_users = User.query.filter_by(role='user').count()
    pending_count = Borrowing.query.filter_by(status='pending').count()
    active_count = Borrowing.query.filter_by(status='approved').count()
    return_req_count = Borrowing.query.filter_by(status='return_requested').count()
    recent_logs = SecurityLog.query.order_by(SecurityLog.timestamp.desc()).limit(10).all()
    books_list = Book.query.order_by(Book.title).all()
    return render_template('admin/dashboard.html',
                           total_books=total_books,
                           total_users=total_users,
                           pending_count=pending_count,
                           active_count=active_count,
                           return_req_count=return_req_count,
                           recent_logs=recent_logs,
                           books_list=books_list)


# ── Books CRUD ────────────────────────────────────────────────────────────────

@admin_bp.route('/books')
@login_required
@admin_required
def books():
    search = request.args.get('search', '')
    if search:
        books_list = Book.query.filter(
            db.or_(Book.title.ilike(f'%{search}%'), Book.author.ilike(f'%{search}%'))
        ).order_by(Book.title).all()
    else:
        books_list = Book.query.order_by(Book.title).all()

    # Build dict: book_id -> list of active/pending borrowings (with dates)
    active_borrowings = {}
    for book in books_list:
        rows = Borrowing.query.filter(
            Borrowing.book_id == book.id,
            Borrowing.status.in_(['approved', 'pending'])
        ).order_by(Borrowing.borrow_date.desc()).all()
        if rows:
            active_borrowings[book.id] = rows

    return render_template('admin/books.html', books=books_list,
                           search=search, active_borrowings=active_borrowings)


@admin_bp.route('/books/add', methods=['GET', 'POST'])
@login_required
@admin_required
def add_book():
    form = BookForm()
    if form.validate_on_submit():
        if form.isbn.data and Book.query.filter_by(isbn=form.isbn.data).first():
            flash('ISBN sudah terdaftar untuk buku lain.', 'danger')
            return render_template('admin/book_form.html', form=form, title='Tambah Buku')

        cover_filename = _save_cover(form.cover_image.data)

        book = Book(
            title=form.title.data,
            author=form.author.data,
            isbn=form.isbn.data or None,
            publisher=form.publisher.data,
            year=form.year.data,
            category=form.category.data,
            total_stock=form.total_stock.data,
            stock=form.total_stock.data,
            description=form.description.data,
            cover_image=cover_filename
        )
        db.session.add(book)
        db.session.commit()
        _log('BOOK_ADDED', f'Buku ditambahkan: "{book.title}" (ID: {book.id})')
        flash('Buku berhasil ditambahkan!', 'success')
        return redirect(url_for('admin.books'))

    return render_template('admin/book_form.html', form=form, title='Tambah Buku')


@admin_bp.route('/books/edit/<int:book_id>', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_book(book_id):
    book = db.session.get(Book, book_id)
    if not book:
        abort(404)

    form = BookForm(obj=book)
    if form.validate_on_submit():
        if form.isbn.data:
            existing = Book.query.filter(Book.isbn == form.isbn.data, Book.id != book_id).first()
            if existing:
                flash('ISBN sudah digunakan buku lain.', 'danger')
                return render_template('admin/book_form.html', form=form, title='Edit Buku', book=book)

        stock_diff = form.total_stock.data - book.total_stock
        book.title = form.title.data
        book.author = form.author.data
        book.isbn = form.isbn.data or None
        book.publisher = form.publisher.data
        book.year = form.year.data
        book.category = form.category.data
        book.total_stock = form.total_stock.data
        book.stock = max(0, book.stock + stock_diff)
        book.description = form.description.data
        book.updated_at = datetime.utcnow()

        # Update cover jika ada file baru
        if form.cover_image.data and form.cover_image.data.filename:
            new_cover = _save_cover(form.cover_image.data)
            if new_cover:
                _delete_cover(book.cover_image)
                book.cover_image = new_cover

        db.session.commit()

        _log('BOOK_UPDATED', f'Buku diperbarui: "{book.title}" (ID: {book.id})')
        flash('Buku berhasil diperbarui!', 'success')
        return redirect(url_for('admin.books'))

    return render_template('admin/book_form.html', form=form, title='Edit Buku', book=book)


@admin_bp.route('/books/delete/<int:book_id>', methods=['POST'])
@login_required
@admin_required
def delete_book(book_id):
    book = db.session.get(Book, book_id)
    if not book:
        abort(404)

    active = Borrowing.query.filter_by(book_id=book_id, status='approved').count()
    if active > 0:
        flash('Tidak dapat menghapus buku yang sedang dipinjam!', 'danger')
        return redirect(url_for('admin.books'))

    _log('BOOK_DELETED', f'Buku dihapus: "{book.title}" (ID: {book.id})')
    db.session.delete(book)
    db.session.commit()
    flash('Buku berhasil dihapus!', 'success')
    return redirect(url_for('admin.books'))


# ── Users CRUD ────────────────────────────────────────────────────────────────

@admin_bp.route('/users')
@login_required
@admin_required
def users():
    users_list = User.query.order_by(User.role, User.username).all()
    return render_template('admin/users.html', users=users_list)


@admin_bp.route('/users/add', methods=['GET', 'POST'])
@login_required
@admin_required
def add_user():
    form = UserForm()
    if request.method == 'GET':
        form.is_active.data = True

    if form.validate_on_submit():
        if User.query.filter_by(username=form.username.data).first():
            flash('Username sudah digunakan.', 'danger')
            return render_template('admin/user_form.html', form=form, title='Tambah User')

        if User.query.filter_by(email=form.email.data).first():
            flash('Email sudah terdaftar.', 'danger')
            return render_template('admin/user_form.html', form=form, title='Tambah User')

        user = User(
            username=form.username.data,
            email=form.email.data,
            full_name=form.full_name.data,
            phone=form.phone.data,
            role=form.role.data,
            is_active=form.is_active.data
        )
        password = form.password.data if form.password.data else 'Default@123'
        user.set_password(password)

        db.session.add(user)
        db.session.commit()
        _log('USER_ADDED', f'User ditambahkan: {user.username} (role: {user.role})')
        flash('User berhasil ditambahkan!', 'success')
        return redirect(url_for('admin.users'))

    return render_template('admin/user_form.html', form=form, title='Tambah User')


@admin_bp.route('/users/edit/<int:user_id>', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        abort(404)

    form = UserForm(obj=user)
    if form.validate_on_submit():
        dup_user = User.query.filter(User.username == form.username.data, User.id != user_id).first()
        if dup_user:
            flash('Username sudah digunakan.', 'danger')
            return render_template('admin/user_form.html', form=form, title='Edit User', user=user)

        dup_email = User.query.filter(User.email == form.email.data, User.id != user_id).first()
        if dup_email:
            flash('Email sudah terdaftar.', 'danger')
            return render_template('admin/user_form.html', form=form, title='Edit User', user=user)

        old_role = user.role
        user.username = form.username.data
        user.email = form.email.data
        user.full_name = form.full_name.data
        user.phone = form.phone.data
        user.role = form.role.data
        user.is_active = form.is_active.data

        if form.password.data:
            user.set_password(form.password.data)

        db.session.commit()

        if old_role != form.role.data:
            _log('ROLE_CHANGED',
                 f'Role {user.username} diubah: {old_role} → {form.role.data}')
        else:
            _log('USER_UPDATED', f'User diperbarui: {user.username}')

        flash('User berhasil diperbarui!', 'success')
        return redirect(url_for('admin.users'))

    return render_template('admin/user_form.html', form=form, title='Edit User', user=user)


@admin_bp.route('/users/delete/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def delete_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        abort(404)

    if user.id == current_user.id:
        flash('Tidak dapat menghapus akun Anda sendiri!', 'danger')
        return redirect(url_for('admin.users'))

    _log('USER_DELETED', f'User dihapus: {user.username}')
    db.session.delete(user)
    db.session.commit()
    flash('User berhasil dihapus!', 'success')
    return redirect(url_for('admin.users'))


# ── Borrowings Management ─────────────────────────────────────────────────────

@admin_bp.route('/borrowings')
@login_required
@admin_required
def borrowings():
    status_filter = request.args.get('status', '')
    query = Borrowing.query
    if status_filter:
        query = query.filter_by(status=status_filter)
    borrowings_list = query.order_by(Borrowing.created_at.desc()).all()
    return render_template('admin/borrowings.html',
                           borrowings=borrowings_list,
                           status_filter=status_filter)


@admin_bp.route('/borrowings/update/<int:borrowing_id>', methods=['GET', 'POST'])
@login_required
@admin_required
def update_borrowing(borrowing_id):
    borrowing = db.session.get(Borrowing, borrowing_id)
    if not borrowing:
        abort(404)

    # Build valid choices based on current status (state machine)
    valid_transitions = {
        'pending':          [('approved', 'Setujui (Approved)'), ('rejected', 'Tolak (Rejected)')],
        'approved':         [('returned', 'Konfirmasi Dikembalikan')],
        'return_requested': [('returned', 'Konfirmasi Dikembalikan'), ('approved', 'Tolak — Kembalikan ke Aktif')],
    }

    if borrowing.status not in valid_transitions:
        flash('Status peminjaman ini tidak dapat diubah lagi.', 'warning')
        return redirect(url_for('admin.borrowings'))

    choices = valid_transitions[borrowing.status]
    form = UpdateBorrowingForm(obj=borrowing)
    form.status.choices = choices

    if form.validate_on_submit():
        new_status = form.status.data
        old_status = borrowing.status

        # Server-side state transition validation
        allowed = [c[0] for c in choices]
        if new_status not in allowed:
            flash('Transisi status tidak valid!', 'danger')
            return redirect(url_for('admin.borrowings'))

        # Update book stock
        if new_status == 'approved' and old_status == 'pending':
            if borrowing.book.stock <= 0:
                flash('Stok buku tidak tersedia!', 'danger')
                return redirect(url_for('admin.borrowings'))
            borrowing.book.stock -= 1
        elif new_status == 'returned' and old_status in ('approved', 'return_requested'):
            borrowing.return_date = datetime.utcnow()
            borrowing.book.stock += 1
        elif new_status == 'approved' and old_status == 'return_requested':
            pass  # Admin menolak pengajuan pengembalian, status kembali approved

        borrowing.status = new_status
        borrowing.admin_notes = form.admin_notes.data
        db.session.commit()

        _log('BORROWING_UPDATED',
             f'Status peminjaman #{borrowing_id} ({borrowing.book.title}): {old_status} → {new_status}')
        flash(f'Status diubah menjadi "{new_status}".', 'success')
        return redirect(url_for('admin.borrowings'))

    return render_template('admin/update_borrowing.html', form=form, borrowing=borrowing)


# ── Security Logs ─────────────────────────────────────────────────────────────

@admin_bp.route('/logs')
@login_required
@admin_required
def logs():
    page = request.args.get('page', 1, type=int)
    action_filter = request.args.get('action', '')

    query = SecurityLog.query
    if action_filter:
        query = query.filter(SecurityLog.action.ilike(f'%{action_filter}%'))

    logs_paginated = query.order_by(SecurityLog.timestamp.desc()).paginate(
        page=page, per_page=25, error_out=False
    )
    return render_template('admin/logs.html', logs=logs_paginated, action_filter=action_filter)

from datetime import datetime, timedelta
from functools import wraps

from flask import Blueprint, render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user

from extensions import db
from models import User, Book, Borrowing, SecurityLog
from forms import BorrowForm, ProfileForm, ChangePasswordForm, BatchBorrowForm

# ── Business Rule Constants ───────────────────────────────────────────────────
MAX_ACTIVE_BORROWINGS = 3   # Batas maksimal peminjaman aktif/pending per pengguna

user_bp = Blueprint('user', __name__)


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


# ── Decorator: Restrict route to regular users only (not admin) ───────────────
def user_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for('auth.login'))
        if current_user.is_admin():
            # Admin seharusnya tidak menggunakan halaman user biasa
            flash('Admin tidak dapat mengakses halaman pengguna biasa.', 'warning')
            return redirect(url_for('admin.dashboard'))
        return f(*args, **kwargs)
    return decorated_function


@user_bp.route('/dashboard')
@login_required
@user_required
def dashboard():
    recent = Borrowing.query.filter_by(user_id=current_user.id).order_by(
        Borrowing.created_at.desc()
    ).limit(5).all()
    active_count = Borrowing.query.filter_by(user_id=current_user.id, status='approved').count()
    pending_count = Borrowing.query.filter_by(user_id=current_user.id, status='pending').count()
    return render_template('user/dashboard.html',
                           borrowings=recent,
                           active_count=active_count,
                           pending_count=pending_count)


@user_bp.route('/books')
@login_required
@user_required
def books():
    search = request.args.get('search', '')
    category = request.args.get('category', '')

    query = Book.query
    if search:
        query = query.filter(
            db.or_(Book.title.ilike(f'%{search}%'), Book.author.ilike(f'%{search}%'))
        )
    if category:
        query = query.filter_by(category=category)

    books_list = query.order_by(Book.title).all()
    categories = db.session.query(Book.category).distinct().filter(
        Book.category.isnot(None), Book.category != ''
    ).order_by(Book.category).all()
    categories = [c[0] for c in categories]

    return render_template('user/books.html',
                           books=books_list,
                           search=search,
                           categories=categories,
                           selected_category=category)


@user_bp.route('/books/borrow/<int:book_id>', methods=['GET', 'POST'])
@login_required
@user_required
def borrow_book(book_id):
    book = db.session.get(Book, book_id)
    if not book:
        abort(404)

    if book.stock <= 0:
        flash('Maaf, stok buku ini sedang tidak tersedia.', 'warning')
        return redirect(url_for('user.books'))

    # Business rule: Batas maksimal peminjaman aktif/pending per user
    active_count = Borrowing.query.filter(
        Borrowing.user_id == current_user.id,
        Borrowing.status.in_(['pending', 'approved'])
    ).count()
    if active_count >= MAX_ACTIVE_BORROWINGS:
        flash(f'Anda telah mencapai batas maksimal {MAX_ACTIVE_BORROWINGS} peminjaman aktif. '
              f'Kembalikan buku terlebih dahulu sebelum meminjam lagi.', 'warning')
        return redirect(url_for('user.my_borrowings'))

    # Prevent duplicate active/pending borrowing for the same book
    existing = Borrowing.query.filter(
        Borrowing.user_id == current_user.id,
        Borrowing.book_id == book_id,
        Borrowing.status.in_(['pending', 'approved'])
    ).first()

    if existing:
        flash('Anda sudah memiliki peminjaman aktif/pending untuk buku ini.', 'warning')
        return redirect(url_for('user.my_borrowings'))

    form = BorrowForm()
    if form.validate_on_submit():
        due_date = datetime.combine(form.due_date.data, datetime.min.time())
        min_due = datetime.utcnow() + timedelta(days=1)
        max_due = datetime.utcnow() + timedelta(days=30)

        # Business rule validation: enforce borrowing period limits
        if due_date < min_due:
            flash('Tanggal pengembalian minimal 1 hari dari sekarang.', 'danger')
            return render_template('user/borrow_form.html', form=form, book=book)

        if due_date > max_due:
            flash('Tanggal pengembalian maksimal 30 hari dari sekarang.', 'danger')
            return render_template('user/borrow_form.html', form=form, book=book)

        borrowing = Borrowing(
            user_id=current_user.id,
            book_id=book_id,
            due_date=due_date,
            notes=form.notes.data,
            status='pending'
        )
        db.session.add(borrowing)
        db.session.commit()

        _log('BORROW_REQUEST', f'Pengajuan peminjaman: "{book.title}" (ID: {book.id})')
        flash('Pengajuan peminjaman berhasil dikirim! Menunggu persetujuan admin.', 'success')
        return redirect(url_for('user.my_borrowings'))

    form.due_date.data = (datetime.utcnow() + timedelta(days=7)).date()
    return render_template('user/borrow_form.html', form=form, book=book)


@user_bp.route('/borrowings')
@login_required
@user_required
def my_borrowings():
    # Filter by current user's ID — prevents IDOR (users cannot see others' borrowings)
    borrowings_list = Borrowing.query.filter_by(user_id=current_user.id).order_by(
        Borrowing.created_at.desc()
    ).all()
    return render_template('user/my_borrowings.html', borrowings=borrowings_list)


@user_bp.route('/borrowings/cancel/<int:borrowing_id>', methods=['POST'])
@login_required
@user_required
def cancel_borrowing(borrowing_id):
    # Ownership check: ensures users can only cancel THEIR OWN borrowings (IDOR prevention)
    borrowing = Borrowing.query.filter_by(
        id=borrowing_id,
        user_id=current_user.id
    ).first()

    if not borrowing:
        # Log attempted unauthorized access
        try:
            entry = SecurityLog(
                user_id=current_user.id,
                username=current_user.username,
                action='ACCESS_DENIED',
                details=f'Percobaan akses peminjaman orang lain: ID {borrowing_id}',
                ip_address=request.remote_addr
            )
            db.session.add(entry)
            db.session.commit()
        except Exception:
            db.session.rollback()
        abort(403)

    if borrowing.status != 'pending':
        flash('Hanya peminjaman dengan status "pending" yang dapat dibatalkan.', 'danger')
        return redirect(url_for('user.my_borrowings'))

    borrowing.status = 'cancelled'
    db.session.commit()

    _log('BORROW_CANCELLED', f'Peminjaman dibatalkan: "{borrowing.book.title}"')
    flash('Peminjaman berhasil dibatalkan.', 'success')
    return redirect(url_for('user.my_borrowings'))


@user_bp.route('/borrowings/return-request/<int:borrowing_id>', methods=['POST'])
@login_required
@user_required
def request_return(borrowing_id):
    """User mengajukan pengembalian buku — admin harus konfirmasi."""
    borrowing = Borrowing.query.filter_by(
        id=borrowing_id,
        user_id=current_user.id
    ).first()

    if not borrowing:
        try:
            entry = SecurityLog(
                user_id=current_user.id,
                username=current_user.username,
                action='ACCESS_DENIED',
                details=f'Percobaan ajukan pengembalian peminjaman orang lain: ID {borrowing_id}',
                ip_address=request.remote_addr
            )
            db.session.add(entry)
            db.session.commit()
        except Exception:
            db.session.rollback()
        abort(403)

    if borrowing.status != 'approved':
        flash('Hanya peminjaman yang sudah disetujui yang dapat diajukan pengembaliannya.', 'danger')
        return redirect(url_for('user.my_borrowings'))

    borrowing.status = 'return_requested'
    db.session.commit()

    _log('RETURN_REQUESTED', f'Pengajuan pengembalian: "{borrowing.book.title}" (ID: {borrowing.book.id})')
    flash('Pengajuan pengembalian berhasil dikirim! Silakan kembalikan buku ke perpustakaan dan tunggu konfirmasi admin.', 'success')
    return redirect(url_for('user.my_borrowings'))


@user_bp.route('/profile', methods=['GET', 'POST'])
@login_required
@user_required
def profile():
    form = ProfileForm(obj=current_user)
    password_form = ChangePasswordForm()
    active_tab = 'profile'

    if 'submit' in request.form and form.validate_on_submit():
        dup = User.query.filter(
            User.email == form.email.data,
            User.id != current_user.id
        ).first()
        if dup:
            flash('Email sudah digunakan pengguna lain.', 'danger')
            return render_template('user/profile.html', form=form,
                                   password_form=password_form, active_tab=active_tab)

        current_user.full_name = form.full_name.data
        current_user.email = form.email.data
        current_user.phone = form.phone.data
        current_user.address = form.address.data
        db.session.commit()

        _log('PROFILE_UPDATED', 'Profil pengguna diperbarui')
        flash('Profil berhasil diperbarui!', 'success')
        return redirect(url_for('user.profile'))

    return render_template('user/profile.html', form=form,
                           password_form=password_form, active_tab=active_tab)


@user_bp.route('/profile/change-password', methods=['POST'])
@login_required
@user_required
def change_password():
    form = ProfileForm(obj=current_user)
    password_form = ChangePasswordForm()
    active_tab = 'password'

    if password_form.validate_on_submit():
        if not current_user.check_password(password_form.current_password.data):
            _log('PASSWORD_CHANGE_FAILED', 'Percobaan ganti password dengan password lama yang salah')
            flash('Password saat ini tidak benar.', 'danger')
            return render_template('user/profile.html', form=form,
                                   password_form=password_form, active_tab=active_tab)

        current_user.set_password(password_form.new_password.data)
        db.session.commit()

        _log('PASSWORD_CHANGED', 'Password berhasil diubah')
        flash('Password berhasil diubah!', 'success')
        return redirect(url_for('user.profile'))

    return render_template('user/profile.html', form=form,
                           password_form=password_form, active_tab=active_tab)


# ── Batch Borrow (pilih beberapa buku sekaligus) ──────────────────────────────

@user_bp.route('/books/borrow-batch', methods=['GET', 'POST'])
@login_required
@user_required
def borrow_batch():
    form = BatchBorrowForm()

    if request.method == 'GET':
        # Ambil book_ids dari query param (dikirim dari katalog via JS)
        ids_raw = request.args.get('ids', '')
        form.book_ids.data = ids_raw
        try:
            book_ids = [int(i) for i in ids_raw.split(',') if i.strip().isdigit()]
        except ValueError:
            book_ids = []

        if not book_ids:
            flash('Pilih minimal satu buku terlebih dahulu.', 'warning')
            return redirect(url_for('user.books'))

        # Business rule: cek total tidak melebihi batas
        current_active = Borrowing.query.filter(
            Borrowing.user_id == current_user.id,
            Borrowing.status.in_(['pending', 'approved'])
        ).count()
        if current_active + len(book_ids) > MAX_ACTIVE_BORROWINGS:
            available_slots = MAX_ACTIVE_BORROWINGS - current_active
            flash(f'Anda hanya dapat meminjam {available_slots} buku lagi '
                  f'(batas maks {MAX_ACTIVE_BORROWINGS} peminjaman aktif).', 'warning')
            return redirect(url_for('user.books'))

        books_selected = Book.query.filter(Book.id.in_(book_ids)).all()
        unavailable = [b for b in books_selected if b.stock <= 0]
        if unavailable:
            names = ', '.join(f'"{b.title}"' for b in unavailable)
            flash(f'Buku berikut stoknya habis: {names}.', 'danger')
            return redirect(url_for('user.books'))

        form.due_date.data = (datetime.utcnow() + timedelta(days=7)).date()
        return render_template('user/borrow_batch.html', form=form, books=books_selected)

    # POST — proses pengajuan
    if form.validate_on_submit():
        try:
            book_ids = [int(i) for i in form.book_ids.data.split(',') if i.strip().isdigit()]
        except ValueError:
            flash('Data buku tidak valid.', 'danger')
            return redirect(url_for('user.books'))

        if not book_ids:
            flash('Pilih minimal satu buku.', 'warning')
            return redirect(url_for('user.books'))

        due_date = datetime.combine(form.due_date.data, datetime.min.time())
        min_due = datetime.utcnow() + timedelta(days=1)
        max_due = datetime.utcnow() + timedelta(days=30)

        if due_date < min_due or due_date > max_due:
            flash('Tanggal pengembalian harus antara 1 hingga 30 hari dari sekarang.', 'danger')
            books_selected = Book.query.filter(Book.id.in_(book_ids)).all()
            return render_template('user/borrow_batch.html', form=form, books=books_selected)

        created, skipped = [], []
        for book_id in book_ids:
            book = db.session.get(Book, book_id)
            if not book or book.stock <= 0:
                skipped.append(book.title if book else f'ID {book_id}')
                continue

            # Cek duplikat
            existing = Borrowing.query.filter(
                Borrowing.user_id == current_user.id,
                Borrowing.book_id == book_id,
                Borrowing.status.in_(['pending', 'approved'])
            ).first()
            if existing:
                skipped.append(book.title)
                continue

            borrowing = Borrowing(
                user_id=current_user.id,
                book_id=book_id,
                due_date=due_date,
                notes=form.notes.data,
                status='pending'
            )
            db.session.add(borrowing)
            created.append(book.title)

        db.session.commit()

        if created:
            _log('BATCH_BORROW_REQUEST',
                 f'Pengajuan batch peminjaman: {len(created)} buku — {", ".join(created)}')
            flash(f'{len(created)} buku berhasil diajukan untuk dipinjam!', 'success')
        if skipped:
            flash(f'Buku berikut dilewati (stok habis/sudah dipinjam): {", ".join(skipped)}.', 'warning')

        return redirect(url_for('user.my_borrowings'))

    # Validasi gagal — tampilkan ulang form
    try:
        book_ids = [int(i) for i in form.book_ids.data.split(',') if i.strip().isdigit()]
    except (ValueError, AttributeError):
        book_ids = []
    books_selected = Book.query.filter(Book.id.in_(book_ids)).all()
    return render_template('user/borrow_batch.html', form=form, books=books_selected)

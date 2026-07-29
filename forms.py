import re
from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileAllowed
from wtforms import (StringField, PasswordField, BooleanField, SelectField,
                     IntegerField, TextAreaField, DateField, SubmitField, EmailField,
                     HiddenField)
from wtforms.validators import (DataRequired, Email, Length, EqualTo,
                                ValidationError, Optional, NumberRange, Regexp)


class BatchBorrowForm(FlaskForm):
    book_ids = HiddenField('Book IDs', validators=[DataRequired(message='Pilih minimal satu buku')])
    due_date = DateField('Tanggal Kembali (berlaku untuk semua buku)', validators=[
        DataRequired(message='Tanggal kembali wajib diisi')
    ])
    notes = TextAreaField('Catatan', validators=[Optional(), Length(max=500)])
    submit = SubmitField('Ajukan Peminjaman')


class LoginForm(FlaskForm):
    username = StringField('Username', validators=[
        DataRequired(message='Username wajib diisi'),
        Length(min=3, max=80, message='Username harus 3-80 karakter')
    ])
    password = PasswordField('Password', validators=[
        DataRequired(message='Password wajib diisi')
    ])
    remember_me = BooleanField('Ingat Saya')
    submit = SubmitField('Login')


class RegisterForm(FlaskForm):
    username = StringField('Username', validators=[
        DataRequired(),
        Length(min=3, max=80),
        Regexp(r'^[a-zA-Z0-9_]+$',
               message='Username hanya boleh huruf, angka, dan underscore')
    ])
    email = EmailField('Email', validators=[
        DataRequired(), Email(message='Format email tidak valid')
    ])
    full_name = StringField('Nama Lengkap', validators=[
        DataRequired(), Length(min=2, max=150)
    ])
    phone = StringField('No. Telepon', validators=[Optional(), Length(max=20)])
    address = TextAreaField('Alamat', validators=[Optional(), Length(max=500)])
    password = PasswordField('Password', validators=[
        DataRequired(), Length(min=8, message='Password minimal 8 karakter')
    ])
    confirm_password = PasswordField('Konfirmasi Password', validators=[
        DataRequired(), EqualTo('password', message='Password tidak cocok')
    ])
    submit = SubmitField('Daftar')

    def validate_password(self, field):
        """Server-side password strength validation."""
        p = field.data
        if not re.search(r'[A-Z]', p):
            raise ValidationError('Password harus mengandung minimal satu huruf kapital')
        if not re.search(r'[a-z]', p):
            raise ValidationError('Password harus mengandung minimal satu huruf kecil')
        if not re.search(r'\d', p):
            raise ValidationError('Password harus mengandung minimal satu angka')


class BookForm(FlaskForm):
    title = StringField('Judul Buku', validators=[DataRequired(), Length(max=200)])
    author = StringField('Pengarang', validators=[DataRequired(), Length(max=150)])
    isbn = StringField('ISBN', validators=[Optional(), Length(max=20)])
    publisher = StringField('Penerbit', validators=[Optional(), Length(max=150)])
    year = IntegerField('Tahun Terbit', validators=[
        Optional(), NumberRange(min=1000, max=2026, message='Tahun tidak valid')
    ])
    category = StringField('Kategori', validators=[Optional(), Length(max=100)])
    total_stock = IntegerField('Total Stok', validators=[
        DataRequired(), NumberRange(min=1, max=999, message='Stok harus 1-999')
    ])
    description = TextAreaField('Deskripsi', validators=[Optional(), Length(max=2000)])
    cover_image = FileField('Sampul Buku', validators=[
        Optional(),
        FileAllowed(['jpg', 'jpeg', 'png', 'webp'], 'Hanya file gambar (JPG, PNG, WEBP) yang diizinkan'),
    ])
    submit = SubmitField('Simpan')


class BorrowForm(FlaskForm):
    due_date = DateField('Tanggal Kembali', validators=[
        DataRequired(message='Tanggal kembali wajib diisi')
    ])
    notes = TextAreaField('Catatan', validators=[Optional(), Length(max=500)])
    submit = SubmitField('Ajukan Peminjaman')


class UpdateBorrowingForm(FlaskForm):
    status = SelectField('Status Baru', choices=[
        ('approved', 'Setujui (Approved)'),
        ('rejected', 'Tolak (Rejected)'),
        ('returned', 'Konfirmasi Dikembalikan'),
        ('return_requested', 'Tolak Pengembalian → Aktif Kembali')
    ])
    admin_notes = TextAreaField('Catatan Admin', validators=[Optional(), Length(max=500)])
    submit = SubmitField('Update Status')


class ProfileForm(FlaskForm):
    full_name = StringField('Nama Lengkap', validators=[
        DataRequired(), Length(min=2, max=150)
    ])
    email = EmailField('Email', validators=[DataRequired(), Email()])
    phone = StringField('No. Telepon', validators=[Optional(), Length(max=20)])
    address = TextAreaField('Alamat', validators=[Optional(), Length(max=500)])
    submit = SubmitField('Simpan Perubahan')


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField('Password Saat Ini', validators=[DataRequired()])
    new_password = PasswordField('Password Baru', validators=[
        DataRequired(), Length(min=8, message='Password minimal 8 karakter')
    ])
    confirm_password = PasswordField('Konfirmasi Password Baru', validators=[
        DataRequired(), EqualTo('new_password', message='Password tidak cocok')
    ])
    submit = SubmitField('Ganti Password')

    def validate_new_password(self, field):
        p = field.data
        if not re.search(r'[A-Z]', p):
            raise ValidationError('Password harus mengandung minimal satu huruf kapital')
        if not re.search(r'[a-z]', p):
            raise ValidationError('Password harus mengandung minimal satu huruf kecil')
        if not re.search(r'\d', p):
            raise ValidationError('Password harus mengandung minimal satu angka')


class UserForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired(), Length(min=3, max=80)])
    email = EmailField('Email', validators=[DataRequired(), Email()])
    full_name = StringField('Nama Lengkap', validators=[DataRequired(), Length(max=150)])
    phone = StringField('No. Telepon', validators=[Optional(), Length(max=20)])
    role = SelectField('Role', choices=[('user', 'User'), ('admin', 'Admin')])
    is_active = BooleanField('Aktif')
    password = PasswordField('Password (kosongkan jika tidak diubah)', validators=[
        Optional(), Length(min=8, message='Password minimal 8 karakter')
    ])
    submit = SubmitField('Simpan')

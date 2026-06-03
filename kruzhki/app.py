from flask import Flask, render_template, redirect, url_for, request, flash, abort
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, date
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = 'kruzhki-secret-key-2024'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///kruzhki.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Пожалуйста, войдите в систему'

# ─────────────────────────────────────────
# МОДЕЛИ
# ─────────────────────────────────────────

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    fio = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), default='parent')  # parent | admin | manager
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    children = db.relationship('Child', backref='parent', lazy=True, cascade='all, delete-orphan')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role == 'admin'

    @property
    def is_manager(self):
        return self.role in ('admin', 'manager')


class Child(db.Model):
    __tablename__ = 'children'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    age = db.Column(db.Integer, nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    enrollments = db.relationship('Enrollment', backref='child', lazy=True, cascade='all, delete-orphan')


class Circle(db.Model):
    __tablename__ = 'circles'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    category = db.Column(db.String(100))
    age_min = db.Column(db.Integer, default=5)
    age_max = db.Column(db.Integer, default=18)
    max_slots = db.Column(db.Integer, default=15)
    manager_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    schedules = db.relationship('Schedule', backref='circle', lazy=True, cascade='all, delete-orphan')
    enrollments = db.relationship('Enrollment', backref='circle', lazy=True, cascade='all, delete-orphan')

    @property
    def enrolled_count(self):
        return Enrollment.query.filter_by(circle_id=self.id, status='active').count()

    @property
    def free_slots(self):
        return self.max_slots - self.enrolled_count

    @property
    def is_full(self):
        return self.free_slots <= 0


class Schedule(db.Model):
    __tablename__ = 'schedules'
    id = db.Column(db.Integer, primary_key=True)
    circle_id = db.Column(db.Integer, db.ForeignKey('circles.id'), nullable=False)
    day_of_week = db.Column(db.String(20), nullable=False)
    time_start = db.Column(db.String(10), nullable=False)
    time_end = db.Column(db.String(10), nullable=False)


class Enrollment(db.Model):
    __tablename__ = 'enrollments'
    id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.Integer, db.ForeignKey('children.id'), nullable=False)
    circle_id = db.Column(db.Integer, db.ForeignKey('circles.id'), nullable=False)
    enrolled_at = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(20), default='active')  # active | cancelled

    __table_args__ = (
        db.UniqueConstraint('child_id', 'circle_id', name='unique_enrollment'),
    )


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# ─────────────────────────────────────────
# ВСПОМОГАТЕЛЬНЫЕ
# ─────────────────────────────────────────

DAYS_RU = {
    'Понедельник': 'Понедельник',
    'Вторник': 'Вторник',
    'Среда': 'Среда',
    'Четверг': 'Четверг',
    'Пятница': 'Пятница',
    'Суббота': 'Суббота',
    'Воскресенье': 'Воскресенье',
}

CATEGORIES = ['Спорт', 'Творчество', 'Музыка', 'Танцы', 'Программирование', 'Наука', 'Языки', 'Другое']


# ─────────────────────────────────────────
# МАРШРУТЫ — ГЛАВНАЯ
# ─────────────────────────────────────────

@app.route('/')
def index():
    circles = Circle.query.all()
    return render_template('index.html', circles=circles)


@app.route('/catalog')
def catalog():
    category = request.args.get('category', '')
    search = request.args.get('search', '')
    query = Circle.query
    if category:
        query = query.filter_by(category=category)
    if search:
        query = query.filter(Circle.name.ilike(f'%{search}%'))
    circles = query.all()
    return render_template('catalog.html', circles=circles, categories=CATEGORIES,
                           selected_category=category, search=search)


@app.route('/circle/<int:circle_id>')
def circle_detail(circle_id):
    circle = Circle.query.get_or_404(circle_id)
    user_children = []
    enrolled_child_ids = []
    if current_user.is_authenticated:
        user_children = Child.query.filter_by(parent_id=current_user.id).all()
        enrolled_child_ids = [e.child_id for e in
                              Enrollment.query.filter_by(circle_id=circle_id, status='active').all()]
    return render_template('circle_detail.html', circle=circle,
                           user_children=user_children,
                           enrolled_child_ids=enrolled_child_ids)


# ─────────────────────────────────────────
# МАРШРУТЫ — АУТЕНТИФИКАЦИЯ
# ─────────────────────────────────────────

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        fio = request.form.get('fio', '').strip()
        email = request.form.get('email', '').strip()
        phone = request.form.get('phone', '').strip()
        password = request.form.get('password', '')
        confirm = request.form.get('confirm_password', '')

        if not all([fio, email, phone, password]):
            flash('Заполните все обязательные поля', 'error')
            return render_template('register.html')
        if password != confirm:
            flash('Пароли не совпадают', 'error')
            return render_template('register.html')
        if User.query.filter_by(email=email).first():
            flash('Пользователь с таким email уже существует', 'error')
            return render_template('register.html')

        user = User(fio=fio, email=email, phone=phone)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        login_user(user)
        flash('Регистрация прошла успешно!', 'success')
        return redirect(url_for('dashboard'))
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            login_user(user)
            next_page = request.args.get('next')
            return redirect(next_page or url_for('dashboard'))
        flash('Неверный email или пароль', 'error')
    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))


# ─────────────────────────────────────────
# МАРШРУТЫ — ЛИЧНЫЙ КАБИНЕТ
# ─────────────────────────────────────────

@app.route('/dashboard')
@login_required
def dashboard():
    if current_user.is_admin:
        return redirect(url_for('admin_panel'))
    children = Child.query.filter_by(parent_id=current_user.id).all()
    enrollments = []
    for child in children:
        for e in Enrollment.query.filter_by(child_id=child.id, status='active').all():
            enrollments.append({'child': child, 'enrollment': e, 'circle': e.circle})
    return render_template('dashboard.html', children=children, enrollments=enrollments)


@app.route('/child/add', methods=['GET', 'POST'])
@login_required
def add_child():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        age = request.form.get('age', '').strip()
        if not name or not age:
            flash('Заполните все поля', 'error')
            return render_template('add_child.html')
        try:
            age = int(age)
            if age < 1 or age > 18:
                raise ValueError
        except ValueError:
            flash('Возраст должен быть от 1 до 18 лет', 'error')
            return render_template('add_child.html')
        child = Child(name=name, age=age, parent_id=current_user.id)
        db.session.add(child)
        db.session.commit()
        flash(f'Ребёнок {name} добавлен', 'success')
        return redirect(url_for('dashboard'))
    return render_template('add_child.html')


@app.route('/child/<int:child_id>/delete', methods=['POST'])
@login_required
def delete_child(child_id):
    child = Child.query.get_or_404(child_id)
    if child.parent_id != current_user.id:
        abort(403)
    db.session.delete(child)
    db.session.commit()
    flash('Ребёнок удалён из профиля', 'success')
    return redirect(url_for('dashboard'))


# ─────────────────────────────────────────
# МАРШРУТЫ — ЗАПИСЬ
# ─────────────────────────────────────────

@app.route('/enroll', methods=['POST'])
@login_required
def enroll():
    child_id = request.form.get('child_id', type=int)
    circle_id = request.form.get('circle_id', type=int)

    child = Child.query.get_or_404(child_id)
    circle = Circle.query.get_or_404(circle_id)

    if child.parent_id != current_user.id:
        abort(403)

    if circle.is_full:
        flash(f'В кружке «{circle.name}» нет свободных мест', 'error')
        return redirect(url_for('circle_detail', circle_id=circle_id))

    existing = Enrollment.query.filter_by(child_id=child_id, circle_id=circle_id).first()
    if existing:
        if existing.status == 'active':
            flash(f'{child.name} уже записан(а) в этот кружок', 'error')
        else:
            existing.status = 'active'
            existing.enrolled_at = datetime.utcnow()
            db.session.commit()
            flash(f'{child.name} снова записан(а) в кружок «{circle.name}»!', 'success')
        return redirect(url_for('circle_detail', circle_id=circle_id))

    enrollment = Enrollment(child_id=child_id, circle_id=circle_id)
    db.session.add(enrollment)
    db.session.commit()
    flash(f'{child.name} успешно записан(а) в кружок «{circle.name}»!', 'success')
    return redirect(url_for('dashboard'))


@app.route('/cancel/<int:enrollment_id>', methods=['POST'])
@login_required
def cancel_enrollment(enrollment_id):
    enrollment = Enrollment.query.get_or_404(enrollment_id)
    child = enrollment.child
    if child.parent_id != current_user.id and not current_user.is_admin:
        abort(403)
    enrollment.status = 'cancelled'
    db.session.commit()
    flash(f'Запись отменена', 'success')
    return redirect(url_for('dashboard'))


# ─────────────────────────────────────────
# МАРШРУТЫ — АДМИНИСТРАТОР
# ─────────────────────────────────────────

def admin_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            abort(403)
        return f(*args, **kwargs)
    return decorated


@app.route('/admin')
@login_required
@admin_required
def admin_panel():
    circles = Circle.query.all()
    users = User.query.order_by(User.created_at.desc()).all()
    enrollments = Enrollment.query.filter_by(status='active').order_by(Enrollment.enrolled_at.desc()).all()
    return render_template('admin/panel.html', circles=circles, users=users, enrollments=enrollments)


@app.route('/admin/circle/add', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_add_circle():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        description = request.form.get('description', '').strip()
        category = request.form.get('category', '')
        age_min = request.form.get('age_min', 5, type=int)
        age_max = request.form.get('age_max', 18, type=int)
        max_slots = request.form.get('max_slots', 15, type=int)

        if not name:
            flash('Укажите название кружка', 'error')
            return render_template('admin/circle_form.html', categories=CATEGORIES, days=DAYS_RU)

        circle = Circle(name=name, description=description, category=category,
                        age_min=age_min, age_max=age_max, max_slots=max_slots)
        db.session.add(circle)
        db.session.flush()

        # Расписание
        days = request.form.getlist('day[]')
        starts = request.form.getlist('time_start[]')
        ends = request.form.getlist('time_end[]')
        for day, ts, te in zip(days, starts, ends):
            if day and ts and te:
                sched = Schedule(circle_id=circle.id, day_of_week=day,
                                 time_start=ts, time_end=te)
                db.session.add(sched)

        db.session.commit()
        flash(f'Кружок «{name}» добавлен', 'success')
        return redirect(url_for('admin_panel'))
    return render_template('admin/circle_form.html', categories=CATEGORIES, days=DAYS_RU)


@app.route('/admin/circle/<int:circle_id>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_edit_circle(circle_id):
    circle = Circle.query.get_or_404(circle_id)
    if request.method == 'POST':
        circle.name = request.form.get('name', '').strip()
        circle.description = request.form.get('description', '').strip()
        circle.category = request.form.get('category', '')
        circle.age_min = request.form.get('age_min', 5, type=int)
        circle.age_max = request.form.get('age_max', 18, type=int)
        circle.max_slots = request.form.get('max_slots', 15, type=int)

        # Обновить расписание
        for s in circle.schedules:
            db.session.delete(s)
        days = request.form.getlist('day[]')
        starts = request.form.getlist('time_start[]')
        ends = request.form.getlist('time_end[]')
        for day, ts, te in zip(days, starts, ends):
            if day and ts and te:
                sched = Schedule(circle_id=circle.id, day_of_week=day,
                                 time_start=ts, time_end=te)
                db.session.add(sched)

        db.session.commit()
        flash(f'Кружок обновлён', 'success')
        return redirect(url_for('admin_panel'))
    return render_template('admin/circle_form.html', circle=circle,
                           categories=CATEGORIES, days=DAYS_RU)


@app.route('/admin/circle/<int:circle_id>/delete', methods=['POST'])
@login_required
@admin_required
def admin_delete_circle(circle_id):
    circle = Circle.query.get_or_404(circle_id)
    db.session.delete(circle)
    db.session.commit()
    flash('Кружок удалён', 'success')
    return redirect(url_for('admin_panel'))


@app.route('/admin/enrollment/<int:enrollment_id>/cancel', methods=['POST'])
@login_required
@admin_required
def admin_cancel_enrollment(enrollment_id):
    enrollment = Enrollment.query.get_or_404(enrollment_id)
    enrollment.status = 'cancelled'
    db.session.commit()
    flash('Запись отменена', 'success')
    return redirect(url_for('admin_panel'))


# ─────────────────────────────────────────
# ИНИЦИАЛИЗАЦИЯ БД И ТЕСТОВЫЕ ДАННЫЕ
# ─────────────────────────────────────────

def seed_data():
    if User.query.first():
        return

    admin = User(fio='Администратор', email='admin@kruzhki.kz', phone='+7 700 000 0000', role='admin')
    admin.set_password('admin123')
    db.session.add(admin)

    circles_data = [
        ('Робототехника', 'Создаём роботов из LEGO и Arduino. Дети учатся программировать и конструировать.', 'Программирование', 8, 14, 12),
        ('Рисование и живопись', 'Акварель, гуашь, карандаш. Развиваем творческое мышление и художественный вкус.', 'Творчество', 5, 16, 15),
        ('Футбол', 'Тренировки на свежем воздухе. Техника, тактика, командный дух.', 'Спорт', 7, 15, 20),
        ('Английский язык', 'Разговорный английский для детей. Игры, песни, диалоги.', 'Языки', 6, 12, 10),
        ('Танцы (хип-хоп)', 'Современные танцевальные направления. Пластика, ритм, стиль.', 'Танцы', 9, 16, 14),
        ('Шахматы', 'Логика, стратегия, концентрация. Турниры и разбор партий.', 'Наука', 6, 18, 16),
    ]

    schedules_data = [
        [(  'Вторник', '15:00', '16:30'), ('Четверг', '15:00', '16:30')],
        [(  'Понедельник', '14:00', '15:30'), ('Среда', '14:00', '15:30')],
        [(  'Понедельник', '16:00', '17:30'), ('Среда', '16:00', '17:30'), ('Пятница', '16:00', '17:30')],
        [(  'Вторник', '14:00', '15:00'), ('Четверг', '14:00', '15:00')],
        [(  'Суббота', '10:00', '11:30')],
        [(  'Среда', '15:00', '16:00'), ('Суббота', '11:00', '12:00')],
    ]

    for (name, desc, cat, amin, amax, slots), scheds in zip(circles_data, schedules_data):
        c = Circle(name=name, description=desc, category=cat,
                   age_min=amin, age_max=amax, max_slots=slots)
        db.session.add(c)
        db.session.flush()
        for day, ts, te in scheds:
            db.session.add(Schedule(circle_id=c.id, day_of_week=day, time_start=ts, time_end=te))

    db.session.commit()
    print('✓ Тестовые данные добавлены')


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        seed_data()
    app.run(debug=True, port=5000)

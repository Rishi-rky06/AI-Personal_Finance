
import datetime
from decimal import Decimal
from dateutil.relativedelta import relativedelta 

from django.shortcuts import render, redirect, get_object_or_404, HttpResponse
from django.views import View
from django.contrib.auth import login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.mail import send_mail
from django.conf import settings

from tracker.forms import RegisterForm, TransactionForm, GoalForm, CategoryForm
from tracker.models import Transaction, Goal, Category, EXCHANGE_RATES_TO_INR
from tracker.admin import TransactionResource
import json
import os
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth import authenticate, login
from datetime import date
from decimal import Decimal
from .models import Transaction, Goal
from django.http import JsonResponse

def health_check(request):
    return JsonResponse({'status': 'ok'})


# Helpers 

def _to_inr(amount, currency):
    """Convert a positive amount in any currency to INR."""
    rate = EXCHANGE_RATES_TO_INR.get(currency, Decimal('1.00'))
    return (Decimal(str(amount)) * rate).quantize(Decimal('0.01'))


def _sum_inr(qs):
    """Sum a queryset of Transaction objects, each converted to INR."""
    return sum((_to_inr(t.amount, t.currency) for t in qs), Decimal('0.00'))


def _net_expense_inr(user, start_date=None, category=None):
    """
    Net expense = Expenses − Refunds (both converted to INR).
    Optionally filter by start_date and/or category.
    """
    exp_qs = Transaction.objects.filter(user=user, transaction_type='Expense')
    ref_qs = Transaction.objects.filter(user=user, transaction_type='Refund')
    if start_date:
        exp_qs = exp_qs.filter(date__gte=start_date)
        ref_qs = ref_qs.filter(date__gte=start_date)
    if category:
        exp_qs = exp_qs.filter(category=category)
        ref_qs = ref_qs.filter(category=category)
    return _sum_inr(exp_qs) - _sum_inr(ref_qs)


def _income_inr(user, start_date=None):
    qs = Transaction.objects.filter(user=user, transaction_type='Income')
    if start_date:
        qs = qs.filter(date__gte=start_date)
    return _sum_inr(qs)


def _goal_figure(goal, user):
    """Return the current INR figure for a goal based on its basis."""
    sd = goal.start_date
    if goal.basis == 'income':
        return _income_inr(user, start_date=sd)
    elif goal.basis == 'expense':
        return _net_expense_inr(user, start_date=sd)
    elif goal.basis == 'category':
        return _net_expense_inr(user, start_date=sd, category=goal.category)
    else:  # 'net'
        return _income_inr(user, start_date=sd) - _net_expense_inr(user, start_date=sd)


def _check_budget_overrun(user):
    income  = _income_inr(user)
    expense = _net_expense_inr(user)
    if expense > income and user.email:
        try:
            send_mail(
                subject='⚠️ Budget Overrun Alert — Finance Tracker',
                message=(
                    f'Hi {user.username},\n\n'
                    f'Your total expenses (₹{expense}) have exceeded your total income (₹{income}).\n'
                    'Please review your spending on your dashboard.\n\n— Finance Tracker'
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                fail_silently=True,
            )
        except Exception:
            pass


def _last_6_months():
    """
    Return a list of (month_start, month_end, label) for the last 6 calendar months
    including the current month. Uses relativedelta so Feb/short months are correct.
    """
    today = datetime.date.today()
    # Start of current month
    current_month_start = today.replace(day=1)
    months = []
    for i in range(5, -1, -1):
        # Go back i months from current month start
        ms = current_month_start - relativedelta(months=i)
        # Last day = day before first day of next month
        me = (ms + relativedelta(months=1)) - datetime.timedelta(days=1)
        months.append((ms, me, ms.strftime('%b %Y')))
    return months


# Auth

class RegisterView(View):
    def get(self, request):
        return render(request, 'tracker/register.html', {'form': RegisterForm()})

    def post(self, request):
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()

            # get raw password from form
            password = form.cleaned_data.get('password1')

            # authenticate user (IMPORTANT)
            user = authenticate(
                request,
                username=user.username,
                password=password
            )

            if user is not None:
                login(request, user)

            messages.success(request, 'Account created successfully!')
            return redirect('dashboard')

        return render(request, 'tracker/register.html', {'form': form})


# Dashboard 

class DashboardView(LoginRequiredMixin, View):
    def get(self, request):
        u = request.user

        # All-time summary (Refunds reduce expense total)
        total_income  = _income_inr(u)
        total_expense = _net_expense_inr(u)
        net_savings   = total_income - total_expense

        # Goal progress
        goals = Goal.objects.filter(user=u).select_related('category')
        goal_progress = []
        for goal in goals:
            figure = _goal_figure(goal, u)
            if goal.target_amount > 0:
                pct = min((figure / goal.target_amount) * 100, Decimal('100'))
            else:
                pct = Decimal('0')
            goal_progress.append({
                'goal':     goal,
                'progress': max(pct, Decimal('0')),
                'figure':   figure,
            })

        # Last 6 calendar months — correct month boundaries, no Feb bug
        monthly_data = []
        for ms, me, label in _last_6_months():
            inc_qs = Transaction.objects.filter(
                user=u, transaction_type='Income',
                date__gte=ms, date__lte=me,
            )
            exp_qs = Transaction.objects.filter(
                user=u, transaction_type='Expense',
                date__gte=ms, date__lte=me,
            )
            ref_qs = Transaction.objects.filter(
                user=u, transaction_type='Refund',
                date__gte=ms, date__lte=me,
            )
            inc_total = float(_sum_inr(inc_qs))
            # Net expense for chart = expense - refunds for that month
            exp_total = float(_sum_inr(exp_qs) - _sum_inr(ref_qs))
            monthly_data.append({
                'label':   label,
                'income':  inc_total,
                'expense': max(exp_total, 0),   # clamp to 0 if refunds > expenses
            })

        context = {
            'transactions':  Transaction.objects.filter(user=u)[:10],
            'total_income':  total_income,
            'total_expense': total_expense,
            'net_savings':   net_savings,
            'goal_progress': goal_progress,
            'monthly_data':  monthly_data,
        }
        return render(request, 'tracker/dashboard.html', context)


# Transactions
class TransactionCreateView(LoginRequiredMixin, View):
    def get(self, request):
        return render(request, 'tracker/transaction_form.html',
                      {'form': TransactionForm(user=request.user), 'action': 'Add'})

    def post(self, request):
        form = TransactionForm(request.user, request.POST, request.FILES)
        if form.is_valid():
            t = form.save(commit=False)
            t.user = request.user
            t.save()
            messages.success(request, 'Transaction added!')
            # ── Notifications ──────────────────────────────────────
            _check_budget_overrun(request.user)
            _check_large_transaction(request.user, t)          # NEW
            for goal in Goal.objects.filter(user=request.user): # NEW
                _check_goal_milestones(request.user, goal)
            # ───────────────────────────────────────────────────────
            return redirect('dashboard')
        return render(request, 'tracker/transaction_form.html', {'form': form, 'action': 'Add'})


class TransactionEditView(LoginRequiredMixin, View):
    def get(self, request, pk):
        # instance=t makes the form pre-populate with all existing values automatically
        t = get_object_or_404(Transaction, pk=pk, user=request.user)
        form = TransactionForm(user=request.user, instance=t)
        return render(request, 'tracker/transaction_form.html', {'form': form, 'action': 'Edit'})

    def post(self, request, pk):
        t = get_object_or_404(Transaction, pk=pk, user=request.user)
        form = TransactionForm(request.user, request.POST, request.FILES, instance=t)
        if form.is_valid():
            form.save()
            messages.success(request, 'Transaction updated!')
            return redirect('transaction_list')
        return render(request, 'tracker/transaction_form.html', {'form': form, 'action': 'Edit'})


class TransactionDeleteView(LoginRequiredMixin, View):
    def post(self, request, pk):
        t = get_object_or_404(Transaction, pk=pk, user=request.user)
        t.delete()
        messages.success(request, 'Transaction deleted.')
        return redirect('transaction_list')


class TransactionListView(LoginRequiredMixin, View):
    def get(self, request):
        qs = Transaction.objects.filter(user=request.user)
        t_type   = request.GET.get('type')
        category = request.GET.get('category')
        if t_type:
            qs = qs.filter(transaction_type=t_type)
        if category:
            qs = qs.filter(category__id=category)
        return render(request, 'tracker/transaction_list.html', {
            'transactions': qs,
            'categories':   Category.objects.filter(user=request.user),
        })


# Goals 

class GoalCreateView(LoginRequiredMixin, View):
    def get(self, request):
        return render(request, 'tracker/goal_form.html',
                      {'form': GoalForm(user=request.user)})

    def post(self, request):
        form = GoalForm(request.user, request.POST)
        if form.is_valid():
            g = form.save(commit=False)
            g.user = request.user
            g.save()
            messages.success(request, 'Goal created!')
            return redirect('dashboard')
        return render(request, 'tracker/goal_form.html', {'form': form})


class GoalDeleteView(LoginRequiredMixin, View):
    def post(self, request, pk):
        g = get_object_or_404(Goal, pk=pk, user=request.user)
        g.delete()
        messages.success(request, 'Goal removed.')
        return redirect('dashboard')


# Categories 

class CategoryListView(LoginRequiredMixin, View):
    def get(self, request):
        return render(request, 'tracker/category_list.html', {
            'categories': Category.objects.filter(user=request.user),
            'form':       CategoryForm(),
        })

    def post(self, request):
        form = CategoryForm(request.POST)
        if form.is_valid():
            cat = form.save(commit=False)
            cat.user = request.user
            cat.save()
            messages.success(request, 'Category added!')
        return redirect('category_list')


class CategoryDeleteView(LoginRequiredMixin, View):
    def post(self, request, pk):
        cat = get_object_or_404(Category, pk=pk, user=request.user)
        cat.delete()
        messages.success(request, 'Category deleted. Existing transactions are kept.')
        return redirect('category_list')


# Report form

@login_required
def report_form(request):
    """Show the date-range picker page."""
    return render(request, 'tracker/report_form.html')


# Export 
@login_required
def export_transactions(request):
    from_str = request.GET.get('from_date', '').strip()
    to_str   = request.GET.get('to_date', '').strip()

    try:
        from_date = datetime.date.fromisoformat(from_str)
        to_date   = datetime.date.fromisoformat(to_str)
    except ValueError:
        return render(request, 'tracker/report_form.html', {
            'error': 'Please select both a valid from date and to date.',
        })

    if to_date < from_date:
        return render(request, 'tracker/report_form.html', {
            'error': '"To date" cannot be earlier than "From date".',
            'from_date': from_str, 'to_date': to_str,
        })

    qs = Transaction.objects.filter(
        user=request.user, date__gte=from_date, date__lte=to_date,
    ).select_related('category')

    if not qs.exists():
        return render(request, 'tracker/report_form.html', {
            'error': f'No transactions found between {from_date} and {to_date}.',
            'from_date': from_str, 'to_date': to_str,
        })

    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from collections import defaultdict

    wb = openpyxl.Workbook()

    # ── helpers ──────────────────────────────────────────────────────────────
    HEADER_FILL   = PatternFill('solid', fgColor='1F4E79')
    SECTION_FILL  = PatternFill('solid', fgColor='D6E4F0')
    TOTALS_FILL   = PatternFill('solid', fgColor='FFF2CC')
    HEADER_FONT   = Font(bold=True, color='FFFFFF', size=11)
    SECTION_FONT  = Font(bold=True, color='1F4E79', size=11)
    TOTALS_FONT   = Font(bold=True, size=11)
    CENTER        = Alignment(horizontal='center', vertical='center')
    thin          = Side(style='thin', color='CCCCCC')
    BORDER        = Border(left=thin, right=thin, top=thin, bottom=thin)

    def style_row(row_cells, fill=None, font=None, alignment=None, border=BORDER):
        for cell in row_cells:
            if fill:      cell.fill      = fill
            if font:      cell.font      = font
            if alignment: cell.alignment = alignment
            cell.border = border

    def col_width(ws, col, width):
        ws.column_dimensions[get_column_letter(col)].width = width

    # ── Sheet 1: Summary ─────────────────────────────────────────────────────
    ws_sum = wb.active
    ws_sum.title = 'Summary'

    total_income  = _income_inr(request.user)        # all-time kept for reference
    period_income  = _sum_inr(qs.filter(transaction_type='Income'))
    period_expense = _sum_inr(qs.filter(transaction_type='Expense')) \
                   - _sum_inr(qs.filter(transaction_type='Refund'))
    period_savings = period_income - period_expense

    # Title block
    ws_sum.merge_cells('A1:D1')
    ws_sum['A1'] = f'Finance Report  |  {from_date.strftime("%d %b %Y")} → {to_date.strftime("%d %b %Y")}'
    ws_sum['A1'].font      = Font(bold=True, size=14, color='1F4E79')
    ws_sum['A1'].alignment = CENTER
    ws_sum.row_dimensions[1].height = 30

    ws_sum.append([])   # blank row

    # KPI rows
    kpi_rows = [
        ('Total Income (period)',  f'₹{period_income}'),
        ('Total Expenses (period)',f'₹{period_expense}'),
        ('Net Savings (period)',   f'₹{period_savings}'),
    ]
    for label, value in kpi_rows:
        ws_sum.append([label, value])
        r = ws_sum.max_row
        ws_sum.cell(r, 1).font = Font(bold=True)
        ws_sum.cell(r, 2).alignment = Alignment(horizontal='right')

    ws_sum.append([])

    # Category breakdown header
    header = ['Category', 'Income (₹)', 'Expenses (₹)', 'Refunds (₹)', 'Net (₹)', 'Transactions']
    ws_sum.append(header)
    style_row(
        [ws_sum.cell(ws_sum.max_row, c) for c in range(1, 7)],
        fill=HEADER_FILL, font=HEADER_FONT, alignment=CENTER,
    )

    # Group by category
    cat_data = defaultdict(lambda: {'income': Decimal('0'), 'expense': Decimal('0'),
                                    'refund': Decimal('0'), 'count': 0})
    for t in qs:
        key = t.category.name if t.category else 'Uncategorised'
        amount_inr = _to_inr(t.amount, t.currency)
        if t.transaction_type == 'Income':
            cat_data[key]['income']  += amount_inr
        elif t.transaction_type == 'Expense':
            cat_data[key]['expense'] += amount_inr
        elif t.transaction_type == 'Refund':
            cat_data[key]['refund']  += amount_inr
        cat_data[key]['count'] += 1

    for cat_name, d in sorted(cat_data.items()):
        net = d['income'] - d['expense'] + d['refund']
        ws_sum.append([
            cat_name,
            float(d['income']),
            float(d['expense']),
            float(d['refund']),
            float(net),
            d['count'],
        ])

    # Totals row
    ws_sum.append([
        'TOTAL',
        float(sum(d['income']  for d in cat_data.values())),
        float(sum(d['expense'] for d in cat_data.values())),
        float(sum(d['refund']  for d in cat_data.values())),
        float(period_savings),
        sum(d['count'] for d in cat_data.values()),
    ])
    style_row(
        [ws_sum.cell(ws_sum.max_row, c) for c in range(1, 7)],
        fill=TOTALS_FILL, font=TOTALS_FONT,
    )

    # Column widths
    for i, w in enumerate([22, 16, 16, 14, 14, 14], start=1):
        col_width(ws_sum, i, w)

    # ── Sheet 2: Raw transactions (kept for reference) ───────────────────────
    ws_raw = wb.create_sheet('All Transactions')
    raw_headers = ['Date', 'Title', 'Type', 'Category', 'Currency',
                   'Amount', 'Amount (₹)', 'Description']
    ws_raw.append(raw_headers)
    style_row(
        [ws_raw.cell(1, c) for c in range(1, len(raw_headers) + 1)],
        fill=HEADER_FILL, font=HEADER_FONT, alignment=CENTER,
    )
    for t in qs.order_by('date'):
        ws_raw.append([
            t.date.isoformat(),
            t.title,
            t.transaction_type,
            t.category.name if t.category else '',
            t.currency,
            float(t.amount),
            float(_to_inr(t.amount, t.currency)),
            t.description,
        ])
    for i, w in enumerate([12, 26, 10, 16, 8, 12, 12, 30], start=1):
        col_width(ws_raw, i, w)

    # ── Sheet 3: Suggestions ─────────────────────────────────────────────────
    ws_tip = wb.create_sheet('Suggestions')
    ws_tip.merge_cells('A1:B1')
    ws_tip['A1'] = 'Personalised suggestions based on this period'
    ws_tip['A1'].font      = Font(bold=True, size=13, color='1F4E79')
    ws_tip['A1'].alignment = CENTER
    ws_tip.row_dimensions[1].height = 28
    ws_tip.append([])

    suggestions = []

    # Tip 1 — biggest expense category
    if cat_data:
        top_cat = max(
            ((k, v) for k, v in cat_data.items() if v['expense'] > 0),
            key=lambda x: x[1]['expense'], default=(None, None)
        )
        if top_cat[0]:
            suggestions.append((
                f'Your top spending category is "{top_cat[0]}"',
                f'₹{top_cat[1]["expense"]:.2f} spent — consider setting a budget goal for it.',
            ))

    # Tip 2 — savings rate
    if period_income > 0:
        savings_rate = (period_savings / period_income) * 100
        if savings_rate < 20:
            suggestions.append((
                f'Savings rate is only {savings_rate:.1f}%',
                'Aim for at least 20%. Review recurring discretionary expenses.',
            ))
        else:
            suggestions.append((
                f'Great savings rate of {savings_rate:.1f}%!',
                'Keep it up — consider moving surplus to a goal.',
            ))

    # Tip 3 — refund ratio
    total_refunds = sum(d['refund'] for d in cat_data.values())
    if total_refunds > 0:
        suggestions.append((
            'You have refunds in this period',
            f'₹{total_refunds:.2f} refunded — make sure these are reconciled.',
        ))

    ws_tip.append(['Insight', 'Action'])
    style_row(
        [ws_tip.cell(ws_tip.max_row, c) for c in range(1, 3)],
        fill=SECTION_FILL, font=SECTION_FONT,
    )
    for insight, action in suggestions:
        ws_tip.append([insight, action])

    col_width(ws_tip, 1, 38)
    col_width(ws_tip, 2, 52)

    # ── Serialise and return ─────────────────────────────────────────────────
    import io
    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    filename = f'report_{from_date}_to_{to_date}.xlsx'
    response = HttpResponse(
        buffer.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename={filename}'
    return response

#  OpenRouter Chatbot 
import urllib.request
import urllib.error

@csrf_exempt
@login_required
def chat_view(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)

    try:
        body = json.loads(request.body)
        message = body.get('message', '').strip()
    except (json.JSONDecodeError, KeyError):
        return JsonResponse({'error': 'Invalid JSON'}, status=400)

    if not message:
        return JsonResponse({'error': 'Empty message'}, status=400)

    api_key = getattr(settings, 'OPENROUTER_API_KEY', '').strip()
    if not api_key:
        return JsonResponse({'error': 'OpenRouter API key not configured'}, status=500)

    # ── Build financial context from DB ──────────────────────────────────────
    user = request.user
    today = date.today()

    # All transactions for this user
    transactions = Transaction.objects.filter(user=user).select_related('category')

    income_txns  = transactions.filter(transaction_type='Income')
    expense_txns = transactions.filter(transaction_type='Expense')
    refund_txns  = transactions.filter(transaction_type='Refund')

    total_income  = sum(t.amount_in_inr() for t in income_txns)
    total_expense = sum(t.amount_in_inr() for t in expense_txns)
    total_refunds = sum(t.amount_in_inr() for t in refund_txns)
    net_expense   = total_expense - total_refunds
    net_savings   = total_income - net_expense

    # Per-category breakdown (expenses only)
    category_totals = {}
    for t in expense_txns:
        cat_name = t.category.name if t.category else 'Uncategorized'
        category_totals[cat_name] = category_totals.get(cat_name, Decimal('0')) + t.amount_in_inr()

    # Recent 10 transactions (for context, not all of them)
    recent_txns = transactions.order_by('-date')[:10]
    recent_lines = []
    for t in recent_txns:
        cat = t.category.name if t.category else 'No category'
        recent_lines.append(
            f"  • [{t.date}] {t.title} | {t.transaction_type} | "
            f"{t.currency} {t.amount} (₹{t.amount_in_inr()}) | Category: {cat}"
        )

    # Goals + progress
    goals = Goal.objects.filter(user=user).select_related('category')
    goal_lines = []
    for g in goals:
        # Replicate the same progress logic your dashboard uses
        qs = transactions.filter(date__gte=g.start_date, date__lte=g.deadline)
        if g.basis == 'income':
            figure = sum(t.amount_in_inr() for t in qs.filter(transaction_type='Income'))
        elif g.basis == 'expense':
            exp = sum(t.amount_in_inr() for t in qs.filter(transaction_type='Expense'))
            ref = sum(t.amount_in_inr() for t in qs.filter(transaction_type='Refund'))
            figure = exp - ref
        elif g.basis == 'category' and g.category:
            figure = sum(
                t.amount_in_inr()
                for t in qs.filter(transaction_type='Expense', category=g.category)
            )
        else:  # net
            inc = sum(t.amount_in_inr() for t in qs.filter(transaction_type='Income'))
            exp = sum(t.amount_in_inr() for t in qs.filter(transaction_type='Expense'))
            ref = sum(t.amount_in_inr() for t in qs.filter(transaction_type='Refund'))
            figure = inc - exp + ref

        progress = round((figure / g.target_amount * 100), 1) if g.target_amount else 0
        goal_lines.append(
            f"  • {g.name} | Basis: {g.get_basis_display()} | "
            f"Target: ₹{g.target_amount} | Current: ₹{figure:.2f} | "
            f"Progress: {progress}% | {g.start_date} → {g.deadline}"
        )

    # All categories the user has created
    all_categories = Category.objects.filter(user=user).values_list('name', flat=True)

    # Breakdown by category for ALL transaction types
    category_breakdown = {}
    for t in transactions:
        cat_name = t.category.name if t.category else 'Uncategorized'
        ttype = t.transaction_type
        if cat_name not in category_breakdown:
            category_breakdown[cat_name] = {'Income': Decimal('0'), 'Expense': Decimal('0'), 'Refund': Decimal('0')}
        category_breakdown[cat_name][ttype] += t.amount_in_inr()

    cat_lines = []
    for cat, totals in sorted(category_breakdown.items(), key=lambda x: -x[1]['Expense']):
        cat_lines.append(
            f"  • {cat} | Expense: ₹{totals['Expense']:.2f} | "
            f"Income: ₹{totals['Income']:.2f} | Refund: ₹{totals['Refund']:.2f}"
        )

    financial_context = f"""
    === USER FINANCIAL SUMMARY (as of {today}) ===

    OVERVIEW (all-time, in INR):
    Total Income:    ₹{total_income:.2f}
    Total Expenses:  ₹{total_expense:.2f}
    Total Refunds:   ₹{total_refunds:.2f}
    Net Expenses:    ₹{net_expense:.2f}  (after refunds)
    Net Savings:     ₹{net_savings:.2f}

    EXPENSE BREAKDOWN BY CATEGORY:
    {chr(10).join(cat_lines) if cat_lines else '  No categorized expenses yet.'}

    GOALS:
    {chr(10).join(goal_lines) if goal_lines else '  No goals set yet.'}

    RECENT 10 TRANSACTIONS:
    {chr(10).join(recent_lines) if recent_lines else '  No transactions yet.'}
    
    AVAILABLE CATEGORIES:
    {', '.join(all_categories) if all_categories else 'None created yet.'}
    """.strip()

    # ── Call OpenRouter ───────────────────────────────────────────────────────
    url = "https://openrouter.ai/api/v1/chat/completions"

    payload = json.dumps({
        "model": "openai/gpt-oss-20b",
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are Bahubali, a helpful personal finance assistant embedded in a finance tracker app. "
                    "Help users with budgeting, saving, expense management, and financial planning. "
                    "Keep answers concise and practical. Amounts are in Indian Rupees (INR).\n\n"
                    "Below is the user's real financial data from the app. "
                    "Use it to give personalised, specific answers:\n\n"
                    + financial_context
                )
            },
            {
                "role": "user",
                "content": message
            }
        ]
    }).encode('utf-8')

    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost:8000",
            "X-Title": "Finance Tracker"
        },
        method='POST',
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            reply = data['choices'][0]['message']['content']
            return JsonResponse({'reply': reply})

    except urllib.error.HTTPError as e:
        error_body = e.read().decode('utf-8')
        print(f'OpenRouter HTTPError {e.code}: {error_body}')
        return JsonResponse({'error': f'OpenRouter API error {e.code}: {error_body}'}, status=502)

    except urllib.error.URLError as e:
        print(f'OpenRouter URLError: {e.reason}')
        return JsonResponse({'error': f'Network error: {e.reason}'}, status=502)

    except (KeyError, IndexError) as e:
        print(f'OpenRouter parse error: {e} | Response: {data}')
        return JsonResponse({'error': 'Unexpected response format'}, status=502)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({'error': str(e)}, status=502)
    
# ── Add this import at the top of views.py ──────────────────────────────────
from tracker.utils.email import _send_email

# ── NOTIFICATION HELPERS ─────────────────────────────────────────────────────

# 1. EXISTING — budget overrun (replace your old version to use SendGrid)
def _check_budget_overrun(user):
    income  = _income_inr(user)
    expense = _net_expense_inr(user)
    if expense > income and user.email:
        _send_email(
            to_email=user.email,
            subject='⚠️ Budget Overrun Alert — Finance Tracker',
            html_content=f"""
            <p>Hi <strong>{user.username}</strong>,</p>
            <p>Your total expenses (<strong>₹{expense}</strong>) have exceeded
               your total income (<strong>₹{income}</strong>).</p>
            <p>Please review your spending on your dashboard.</p>
            <p>— Finance Tracker</p>
            """,
        )


# 2. NEW — Goal milestone alert (50 / 90 / 100 %)
GOAL_MILESTONE_PCT = [50, 90, 100]

def _check_goal_milestones(user, goal):
    """
    Call this whenever a transaction is saved.
    Sends an email the FIRST time each milestone is crossed.
    Uses goal.notified_pct (a JSONField or IntegerField) to avoid repeat emails.
    """
    figure = _goal_figure(goal, user)
    if goal.target_amount <= 0:
        return
    pct = int((figure / goal.target_amount) * 100)

    for milestone in GOAL_MILESTONE_PCT:
        if pct >= milestone and goal.notified_pct < milestone:
            emoji = '🎉' if milestone == 100 else '📊'
            _send_email(
                to_email=user.email,
                subject=f'{emoji} Goal "{goal.name}" is {milestone}% complete!',
                html_content=f"""
                <p>Hi <strong>{user.username}</strong>,</p>
                <p>Your goal <strong>"{goal.name}"</strong> has reached
                   <strong>{milestone}%</strong> of its target
                   (₹{figure} / ₹{goal.target_amount}).</p>
                {'<p>🎊 You have hit your target — great work!</p>' if milestone == 100 else ''}
                <p>— Finance Tracker</p>
                """,
            )
            goal.notified_pct = milestone
            goal.save(update_fields=['notified_pct'])
            break   # only one email per save; next milestone fires next time


# 3. NEW — Large transaction alert
LARGE_TRANSACTION_THRESHOLD_INR = 10_000   # ₹10,000 — tweak as needed

def _check_large_transaction(user, transaction):
    """Call immediately after a new transaction is saved."""
    amount_inr = _to_inr(transaction.amount, transaction.currency)
    if amount_inr >= LARGE_TRANSACTION_THRESHOLD_INR and user.email:
        _send_email(
            to_email=user.email,
            subject=f'🔔 Large transaction recorded — ₹{amount_inr}',
            html_content=f"""
            <p>Hi <strong>{user.username}</strong>,</p>
            <p>A large transaction was just added to your account:</p>
            <ul>
              <li><strong>Title:</strong> {transaction.title}</li>
              <li><strong>Amount:</strong> {transaction.currency} {transaction.amount}
                  (≈ ₹{amount_inr})</li>
              <li><strong>Type:</strong> {transaction.transaction_type}</li>
              <li><strong>Date:</strong> {transaction.date}</li>
            </ul>
            <p>If this wasn't you, please review your account.</p>
            <p>— Finance Tracker</p>
            """,
        )


# 4. NEW — Monthly summary (call from a management command or Celery beat)
def send_monthly_summary(user):
    """
    Summarise last calendar month for the user and email it.
    Call this from a management command scheduled on the 1st of each month.
    """
    today = datetime.date.today()
    first_of_this_month = today.replace(day=1)
    last_month_end   = first_of_this_month - datetime.timedelta(days=1)
    last_month_start = last_month_end.replace(day=1)

    inc_qs = Transaction.objects.filter(
        user=user, transaction_type='Income',
        date__gte=last_month_start, date__lte=last_month_end,
    )
    exp_qs = Transaction.objects.filter(
        user=user, transaction_type='Expense',
        date__gte=last_month_start, date__lte=last_month_end,
    )
    ref_qs = Transaction.objects.filter(
        user=user, transaction_type='Refund',
        date__gte=last_month_start, date__lte=last_month_end,
    )
    income  = _sum_inr(inc_qs)
    expense = _sum_inr(exp_qs) - _sum_inr(ref_qs)
    savings = income - expense

    # Per-category breakdown
    categories = Category.objects.filter(user=user)
    cat_rows = ''
    for cat in categories:
        cat_exp = _net_expense_inr(user, start_date=last_month_start, category=cat)
        if cat_exp > 0:
            cat_rows += f'<tr><td>{cat.name}</td><td>₹{cat_exp}</td></tr>'

    month_label = last_month_start.strftime('%B %Y')
    _send_email(
        to_email=user.email,
        subject=f'📅 Your {month_label} Finance Summary',
        html_content=f"""
        <p>Hi <strong>{user.username}</strong>, here's your summary for
           <strong>{month_label}</strong>:</p>
        <table border="1" cellpadding="6" cellspacing="0">
          <tr><td><strong>Total Income</strong></td><td>₹{income}</td></tr>
          <tr><td><strong>Total Expenses</strong></td><td>₹{expense}</td></tr>
          <tr><td><strong>Net Savings</strong></td><td>₹{savings}</td></tr>
        </table>
        {'<h3>Spending by category</h3><table border="1" cellpadding="6" cellspacing="0">' + cat_rows + '</table>' if cat_rows else ''}
        <p>— Finance Tracker</p>
        """,
    )
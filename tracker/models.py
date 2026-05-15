# tracker/models.py
from django.db import models
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from decimal import Decimal

CURRENCY_CHOICES = [
    ('INR', 'INR - Indian Rupee ₹'),
    ('USD', 'USD - US Dollar $'),
    ('EUR', 'EUR - Euro €'),
    ('GBP', 'GBP - British Pound £'),
]

# Current rates (April 2026) — to INR
EXCHANGE_RATES_TO_INR = {
    'INR': Decimal('1.00'),
    'USD': Decimal('93.00'),
    'EUR': Decimal('107.60'),
    'GBP': Decimal('125.44'),
}


class Category(models.Model):
    name = models.CharField(max_length=100)
    user = models.ForeignKey(User, on_delete=models.CASCADE)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name_plural = 'Categories'


class Transaction(models.Model):
    TRANSACTION_TYPES = [
        ('Income',  'Income'),
        ('Expense', 'Expense'),
        # Refund = partial/full return on an expense.
        ('Refund',  'Refund'),
    ]

    user             = models.ForeignKey(User, on_delete=models.CASCADE)
    title            = models.CharField(max_length=200)
    
    amount           = models.DecimalField(max_digits=12, decimal_places=2)
    currency         = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default='INR')
    transaction_type = models.CharField(max_length=10, choices=TRANSACTION_TYPES)
    date             = models.DateField()
    category         = models.ForeignKey(
                         Category,
                         on_delete=models.SET_NULL,
                         null=True, blank=True
                       )
    description      = models.TextField(blank=True)
    receipt          = models.FileField(
                         upload_to='receipts/',
                         null=True, blank=True,
                         help_text='Upload an image or PDF receipt'
                       )

    def __str__(self):
        return f"{self.title} — {self.currency} {self.amount} ({self.transaction_type})"

    def amount_in_inr(self):
        """Convert this transaction's amount to INR (always returns positive)."""
        rate = EXCHANGE_RATES_TO_INR.get(self.currency, Decimal('1.00'))
        return (self.amount * rate).quantize(Decimal('0.01'))

    def clean(self):
        if self.amount is not None and self.amount <= 0:
            raise ValidationError('Amount must be greater than zero. For a refund, choose type "Refund".')

    class Meta:
        ordering = ['-date']


class Goal(models.Model):
    GOAL_BASIS_CHOICES = [
        ('net',      'Net Savings (Income − Expenses + Refunds)'),
        ('income',   'Total Income'),
        ('expense',  'Total Expenses (after Refunds)'),
        ('category', 'Category spending limit'),
    ]

    user          = models.ForeignKey(User, on_delete=models.CASCADE)
    name          = models.CharField(max_length=200)
    target_amount = models.DecimalField(max_digits=12, decimal_places=2)
    start_date    = models.DateField(help_text='Count transactions from this date')
    deadline      = models.DateField()
    basis         = models.CharField(max_length=10, choices=GOAL_BASIS_CHOICES, default='net')
    # Used only when basis == 'category'
    category      = models.ForeignKey(
                      Category,
                      on_delete=models.SET_NULL,
                      null=True, blank=True,
                      related_name='goals',
                      help_text='Required when basis is "Category spending limit"'
                    )
    
    # Inside the Goal model, add one field:
    notified_pct  = models.IntegerField(
                      default=0,
                      help_text='Highest milestone % already emailed (0, 50, 90, or 100)'
    )

    def __str__(self):
        return self.name

    def clean(self):
        if self.basis == 'category' and not self.category_id:
            raise ValidationError({'category': 'Please select a category when using "Category spending limit".'})
        if self.start_date and self.deadline and self.deadline <= self.start_date:
            raise ValidationError({'deadline': 'Deadline must be after the start date.'})

    class Meta:
        ordering = ['deadline']
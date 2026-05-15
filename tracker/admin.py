# tracker/admin.py
from django.contrib import admin
from import_export import resources, fields
from import_export.admin import ImportExportModelAdmin
from tracker.models import Transaction, Goal, Category, EXCHANGE_RATES_TO_INR
from decimal import Decimal


class TransactionResource(resources.ModelResource):
    # Extra computed columns
    category_name   = fields.Field(column_name='Category')
    amount_inr      = fields.Field(column_name='Amount (INR equivalent)')
    exchange_rate   = fields.Field(column_name='Exchange Rate Used')

    class Meta:
        model  = Transaction
        fields = (
            'id',
            'user__username',
            'title',
            'description',
            'transaction_type',
            'amount',
            'currency',
            'exchange_rate',     
            'amount_inr',         
            'date',
            'category_name',    
        )
        export_order = fields

    def dehydrate_category_name(self, transaction):
        return transaction.category.name if transaction.category else '—'

    def dehydrate_amount_inr(self, transaction):
        rate = EXCHANGE_RATES_TO_INR.get(transaction.currency, Decimal('1.00'))
        return float((transaction.amount * rate).quantize(Decimal('0.01')))

    def dehydrate_exchange_rate(self, transaction):
        rate = EXCHANGE_RATES_TO_INR.get(transaction.currency, Decimal('1.00'))
        return float(rate)


@admin.register(Transaction)
class TransactionAdmin(ImportExportModelAdmin):
    resource_class = TransactionResource
    list_display   = ['title', 'amount', 'currency', 'transaction_type', 'date', 'user']
    list_filter    = ['transaction_type', 'currency']
    search_fields  = ['title', 'description']


@admin.register(Goal)
class GoalAdmin(admin.ModelAdmin):
    list_display = ['name', 'target_amount', 'start_date', 'deadline', 'basis', 'user']


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'user']
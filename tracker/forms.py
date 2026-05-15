# tracker/forms.py
from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from tracker.models import Transaction, Goal, Category


class RegisterForm(UserCreationForm):
    email = forms.EmailField()

    class Meta:
        model  = User
        fields = ['username', 'email', 'password1', 'password2']


class TransactionForm(forms.ModelForm):
    class Meta:
        model  = Transaction
        fields = [
            'title', 'amount', 'currency', 'transaction_type',
            'date', 'category', 'description', 'receipt',
        ]
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, user=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if user:
            self.fields['category'].queryset = Category.objects.filter(user=user)
        self.fields['receipt'].widget.attrs.update({'accept': 'image/*,application/pdf'})
        # amount: enforce min=0.01 at HTML level too
        self.fields['amount'].widget.attrs.update({'min': '0.01', 'step': '0.01'})

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount is not None and amount <= 0:
            raise forms.ValidationError(
                'Amount must be greater than zero. '
                'To record a refund, choose "Refund" as the transaction type.'
            )
        return amount


class GoalForm(forms.ModelForm):
    class Meta:
        model  = Goal
        fields = ['name', 'target_amount', 'basis', 'category', 'start_date', 'deadline']
        widgets = {
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'deadline':   forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, user=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if user:
            self.fields['category'].queryset = Category.objects.filter(user=user)
        self.fields['category'].required = False
        self.fields['category'].help_text = 'Required only when basis is "Category spending limit".'

    def clean(self):
        cleaned  = super().clean()
        basis    = cleaned.get('basis')
        category = cleaned.get('category')
        start    = cleaned.get('start_date')
        end      = cleaned.get('deadline')

        if basis == 'category' and not category:
            self.add_error('category', 'Please select a category for this goal.')

        if start and end and end <= start:
            self.add_error('deadline', 'Deadline must be after the start date.')

        return cleaned


class CategoryForm(forms.ModelForm):
    class Meta:
        model  = Category
        fields = ['name']
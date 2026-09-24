from decimal import Decimal
from datetime import date

from django import forms
from django.contrib.auth.models import User
from .models import Cita, Paciente, Especialista

FECHA_NACIMIENTO_MINIMA = date(1920, 1, 1)


class PacienteForm(forms.ModelForm):
    class Meta:
        model = Paciente
        fields = [
            'nombres_apellidos', 'dni', 'celular', 'fecha_nacimiento',
            'sexo', 'estado_civil', 'nacionalidad', 'ocupacion', 'domicilio',
            'departamento', 'provincia', 'distrito',
        ]
        widgets = {
            'nombres_apellidos': forms.TextInput(attrs={'class': 'form-control', 'autofocus': True}),
            'dni': forms.TextInput(attrs={'class': 'form-control', 'maxlength': 8}),
            'celular': forms.TextInput(attrs={'class': 'form-control'}),
            'fecha_nacimiento': forms.DateInput(
                attrs={
                    'class': 'form-control',
                    'type': 'date',
                    'min': FECHA_NACIMIENTO_MINIMA.isoformat(),
                    'max': date.today().isoformat(),
                },
                format='%Y-%m-%d'),
            'sexo': forms.Select(attrs={'class': 'form-select'}),
            'estado_civil': forms.Select(attrs={'class': 'form-select'}),
            'nacionalidad': forms.TextInput(attrs={'class': 'form-control'}),
            'ocupacion': forms.TextInput(attrs={'class': 'form-control'}),
            'domicilio': forms.TextInput(attrs={'class': 'form-control'}),
            'departamento': forms.Select(attrs={'class': 'form-select', 'id': 'id_departamento'}),
            'provincia': forms.Select(attrs={'class': 'form-select', 'id': 'id_provincia'}),
            'distrito': forms.Select(attrs={'class': 'form-select', 'id': 'id_distrito'}),
        }
        input_formats = {
            'fecha_nacimiento': ['%Y-%m-%d'],
        }

    def clean_dni(self):
        dni = self.cleaned_data['dni'].strip()
        if not dni.isdigit() or len(dni) != 8:
            raise forms.ValidationError('El DNI debe tener 8 dígitos numéricos.')
        return dni

    def clean_fecha_nacimiento(self):
        fecha = self.cleaned_data['fecha_nacimiento']
        if not fecha:
            return fecha
        if fecha < FECHA_NACIMIENTO_MINIMA:
            raise forms.ValidationError(
                'La fecha de nacimiento no puede ser anterior al 01/01/1920.'
            )
        if fecha > date.today():
            raise forms.ValidationError(
                'La fecha de nacimiento no puede ser futura.'
            )
        return fecha


class EspecialistaForm(forms.ModelForm):
    class Meta:
        model = Especialista
        fields = ['nombres', 'apellidos', 'especialidad', 'celular', 'activo']
        widgets = {
            'nombres': forms.TextInput(attrs={'class': 'form-control'}),
            'apellidos': forms.TextInput(attrs={'class': 'form-control'}),
            'especialidad': forms.Select(attrs={'class': 'form-select'}),
            'celular': forms.TextInput(attrs={'class': 'form-control'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class CitaForm(forms.ModelForm):
    class Meta:
        model = Cita
        fields = [
            'paciente', 'especialista', 'fecha', 'hora_inicio', 'hora_fin',
            'estado', 'motivo', 'observaciones', 'monto_total', 'monto_pagado',
        ]
        widgets = {
            'paciente': forms.Select(attrs={'class': 'form-select'}),
            'especialista': forms.Select(attrs={'class': 'form-select'}),
            'fecha': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'hora_inicio': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'hora_fin': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'estado': forms.Select(attrs={'class': 'form-select'}),
            'motivo': forms.Select(attrs={'class': 'form-select'}),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'monto_total': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'step': '0.01',
                    'min': '0',
                    'placeholder': '0.00',
                }
            ),
            'monto_pagado': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'step': '0.01',
                    'min': '0',
                    'placeholder': '0.00',
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['especialista'].queryset = Especialista.objects.filter(activo=True)
        self.fields['monto_total'].required = False
        self.fields['monto_pagado'].required = False
        if not self.instance.pk:
            self.initial['monto_total'] = None
            self.initial['monto_pagado'] = None

    def clean_monto_total(self):
        return self.cleaned_data.get('monto_total') or Decimal('0')

    def clean_monto_pagado(self):
        return self.cleaned_data.get('monto_pagado') or Decimal('0')


class ReprogramarCitaForm(forms.Form):
    fecha = forms.DateField(
        label='Nueva fecha',
        input_formats=['%Y-%m-%d'],
        widget=forms.DateInput(
            format='%Y-%m-%d',
            attrs={
                'class': 'form-control',
                'type': 'date',
            }
        ),
    )

    hora_inicio = forms.TimeField(
        label='Hora de inicio',
        input_formats=['%H:%M'],
        widget=forms.TimeInput(
            format='%H:%M',
            attrs={
                'class': 'form-control',
                'type': 'time',
                'step': '60',
            }
        ),
    )

    hora_fin = forms.TimeField(
        label='Hora de fin',
        input_formats=['%H:%M'],
        widget=forms.TimeInput(
            format='%H:%M',
            attrs={
                'class': 'form-control',
                'type': 'time',
                'step': '60',
            }
        ),
    )

    observaciones = forms.CharField(
        label='Motivo o nota',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'form-control',
                'rows': 3,
            }
        ),
    )

    def clean(self):
        limpio = super().clean()

        if (
            limpio.get('hora_inicio')
            and limpio.get('hora_fin')
            and limpio['hora_fin'] <= limpio['hora_inicio']
        ):
            self.add_error(
                'hora_fin',
                'La hora de fin debe ser posterior a la hora de inicio.'
            )

        return limpio


class RecepcionistaForm(forms.ModelForm):
    password1 = forms.CharField(
        label='Contraseña', widget=forms.PasswordInput(attrs={'class': 'form-control'})
    )
    password2 = forms.CharField(
        label='Confirmar contraseña', widget=forms.PasswordInput(attrs={'class': 'form-control'})
    )

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name']
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control', 'autofocus': True}),
            'first_name': forms.TextInput(attrs={'class': 'form-control'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control'}),
        }
        labels = {
            'username': 'Usuario',
            'first_name': 'Nombres',
            'last_name': 'Apellidos',
        }

    def clean(self):
        limpio = super().clean()
        p1 = limpio.get('password1')
        p2 = limpio.get('password2')
        if p1 and p2 and p1 != p2:
            self.add_error('password2', 'Las contraseñas no coinciden.')
        return limpio

    def save(self, commit=True):
        usuario = super().save(commit=False)
        usuario.set_password(self.cleaned_data['password1'])
        usuario.is_staff = False  # nunca debe poder entrar a /admin/
        if commit:
            usuario.save()
        return usuario


class CambiarPasswordForm(forms.Form):
    password1 = forms.CharField(
        label='Nueva contraseña', widget=forms.PasswordInput(attrs={'class': 'form-control'})
    )
    password2 = forms.CharField(
        label='Confirmar contraseña', widget=forms.PasswordInput(attrs={'class': 'form-control'})
    )

    def clean(self):
        limpio = super().clean()
        if limpio.get('password1') != limpio.get('password2'):
            self.add_error('password2', 'Las contraseñas no coinciden.')
        return limpio
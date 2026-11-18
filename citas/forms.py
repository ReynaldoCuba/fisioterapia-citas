from decimal import Decimal
from datetime import date
from django.conf import settings

from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from .models import (
    Cita, Paciente, Especialista, PaqueteSesiones, SERVICIOS_CON_TIPO_SESION,
)

FECHA_NACIMIENTO_MINIMA = date(1920, 1, 1)


class PacienteForm(forms.ModelForm):
    class Meta:
        model = Paciente
        fields = [
            'nombres_apellidos', 'dni', 'historia_clinica', 'celular', 'fecha_nacimiento',
            'sexo', 'estado_civil', 'nacionalidad', 'ocupacion', 'domicilio',
            'departamento', 'provincia', 'distrito',
        ]
        widgets = {
            'nombres_apellidos': forms.TextInput(attrs={'class': 'form-control', 'autofocus': True}),
            'historia_clinica': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'placeholder': 'H.C.L. 0000',
                    'maxlength': 30,
                }
            ),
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
        dni = (self.cleaned_data.get('dni') or '').strip()
        if not dni:
            return None
        if not dni.isdigit() or len(dni) != 8:
            raise forms.ValidationError('El DNI debe tener 8 dígitos numéricos.')
        return dni

    def clean_historia_clinica(self):
        return (self.cleaned_data.get('historia_clinica') or '').strip() or None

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
    paciente_mode = forms.ChoiceField(
        label='Paciente',
        choices=[
            ('existente', 'Elegir paciente registrado'),
            ('nuevo', 'Registrar paciente nuevo'),
        ],
        required=False,
        initial='existente',
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_paciente_mode'}),
    )
    nuevo_paciente_nombre = forms.CharField(
        label='Nombre completo',
        required=False,
        max_length=200,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'maxlength': 200,
            'autocomplete': 'name',
        }),
    )
    nuevo_paciente_dni = forms.CharField(
        label='DNI (opcional)',
        required=False,
        max_length=8,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'maxlength': 8,
            'inputmode': 'numeric',
        }),
    )
    pago_inicial = forms.DecimalField(
        label='Abono inicial (S/)',
        required=False,
        min_value=Decimal('0'),
        max_digits=8,
        decimal_places=2,
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0',
            'placeholder': '0.00',
        }),
    )

    class Meta:
        model = Cita
        fields = [
            'paciente', 'especialista', 'fecha', 'hora_inicio', 'hora_fin',
            'estado', 'motivo', 'tipo_sesion', 'monto_total',
        ]
        widgets = {
            'paciente': forms.Select(attrs={'class': 'form-select'}),
            'especialista': forms.Select(attrs={'class': 'form-select'}),
            'fecha': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'hora_inicio': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'hora_fin': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'estado': forms.Select(attrs={'class': 'form-select'}),
            'motivo': forms.Select(attrs={'class': 'form-select'}),
            'tipo_sesion': forms.Select(attrs={'class': 'form-select'}),
            'monto_total': forms.NumberInput(
                attrs={
                    'class': 'form-control',
                    'step': '0.01',
                    'min': '0',
                    'placeholder': '0.00',
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        self.allow_new_patient = kwargs.pop('allow_new_patient', True)
        super().__init__(*args, **kwargs)
        self.fields['especialista'].queryset = Especialista.objects.filter(activo=True)
        self.fields['especialista'].required = False
        self.fields['paciente'].required = False
        if not self.allow_new_patient:
            self.fields['paciente_mode'].choices = [('existente', 'Elegir paciente registrado')]
            self.fields['paciente_mode'].initial = 'existente'
        self.fields['monto_total'].required = False
        
        puede_ver_pagos = bool(
            user
            and (
                user.is_superuser
                or user.groups.filter(
                    name__in=[settings.GRUPO_ADMINISTRADORES, settings.GRUPO_RECEPCIONISTAS]
                ).exists()
            )
        )
        if not puede_ver_pagos:
            self.fields.pop('monto_total')
            self.fields.pop('pago_inicial')
        elif self.instance.pk:
            self.fields.pop('pago_inicial')
        if not self.instance.pk:
            self.initial['monto_total'] = None

    def clean_monto_total(self):
        return self.cleaned_data.get('monto_total') or Decimal('0')

    def clean_nuevo_paciente_dni(self):
        dni = (self.cleaned_data.get('nuevo_paciente_dni') or '').strip()
        if not dni:
            return ''
        if not dni.isdigit() or len(dni) != 8:
            raise forms.ValidationError('El DNI debe tener 8 dígitos numéricos.')
        if Paciente.objects.filter(dni=dni).exists():
            raise forms.ValidationError(
                'Este DNI ya está registrado. Busca y selecciona al paciente existente.'
            )
        return dni

    def clean(self):
        limpio = super().clean()
        paciente_mode = limpio.get('paciente_mode') or 'existente'
        if paciente_mode == 'nuevo':
            nombre = (limpio.get('nuevo_paciente_nombre') or '').strip()
            if not nombre:
                self.add_error('nuevo_paciente_nombre', 'Ingresa el nombre completo del paciente.')
            limpio['nuevo_paciente_nombre'] = nombre
            if not self.allow_new_patient:
                self.add_error('paciente_mode', 'No se puede registrar un paciente desde esta cita.')
        elif paciente_mode == 'existente' and not limpio.get('paciente'):
            self.add_error('paciente', 'Selecciona un paciente registrado.')
        limpio['paciente_mode'] = paciente_mode

        especialista = limpio.get('especialista')
        servicio = limpio.get('motivo')
        if especialista and servicio and especialista.especialidad != servicio:
            self.add_error(
                'especialista',
                'El especialista seleccionado no corresponde al servicio de la cita.',
            )
        if 'pago_inicial' in self.fields:
            pago_inicial = limpio.get('pago_inicial') or Decimal('0')
            monto_total = limpio.get('monto_total') or Decimal('0')
            if pago_inicial > monto_total:
                self.add_error(
                    'pago_inicial',
                    'El abono inicial no puede superar el monto total de la cita.',
                )
                
        if servicio in SERVICIOS_CON_TIPO_SESION:
            if not limpio.get('tipo_sesion'):
                self.add_error('tipo_sesion', 'Selecciona si es cuerpo completo o medio cuerpo.')
        else:
            limpio['tipo_sesion'] = ''

        return limpio

    def clean(self):
        limpio = super().clean()
        especialista = limpio.get('especialista')
        motivo = limpio.get('motivo')
        if especialista and motivo and especialista.especialidad != motivo:
            self.add_error(
                'especialista',
                'El especialista seleccionado no atiende el servicio elegido.',
            )
        return limpio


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
        elif p1:
            usuario = User(
                username=limpio.get('username', ''),
                first_name=limpio.get('first_name', ''),
                last_name=limpio.get('last_name', ''),
            )
            try:
                validate_password(p1, user=usuario)
            except ValidationError as error:
                self.add_error('password1', error)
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

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        limpio = super().clean()
        if limpio.get('password1') != limpio.get('password2'):
            self.add_error('password2', 'Las contraseñas no coinciden.')
        elif limpio.get('password1'):
            try:
                validate_password(limpio['password1'], user=self.user)
            except ValidationError as error:
                self.add_error('password1', error)
        return limpio


class PagoCitaForm(forms.Form):
    monto_total = forms.DecimalField(
        label='Monto total (S/)', min_value=Decimal('0'), max_digits=8,
        decimal_places=2,
    )
    monto = forms.DecimalField(
        label='Nuevo pago (S/)', min_value=Decimal('0'), max_digits=8,
        decimal_places=2,
    )


class RegistrarAbonoPaqueteForm(forms.Form):
    monto = forms.DecimalField(
        label='Nuevo abono (S/)', min_value=Decimal('0.01'), max_digits=8,
        decimal_places=2,
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0.01',
            'placeholder': '0.00',
            'required': True,
        }),
    )


class PaqueteForm(forms.ModelForm):
    pago_inicial = forms.DecimalField(
        label='Nuevo abono o cuota (S/)', min_value=Decimal('0'), max_digits=8,
        decimal_places=2, required=False,
        widget=forms.NumberInput(attrs={
            'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': '0.00',
        }),
    )

    class Meta:
        model = PaqueteSesiones
        fields = [
            'paciente', 'servicio', 'especialista',
            'sesiones_total', 'precio_paquete',
            'fecha_inicio',
            'observaciones',
        ]
        widgets = {
            'paciente': forms.Select(attrs={'class': 'form-select'}),
            'especialista': forms.Select(attrs={'class': 'form-select'}),
            'servicio': forms.Select(attrs={'class': 'form-select'}),
            'sesiones_total': forms.NumberInput(attrs={
                'class': 'form-control', 'min': '1', 'max': '100',
            }),
            'precio_paquete': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': '0.00',
            }),
            'fecha_inicio': forms.DateInput(
                attrs={'class': 'form-control', 'type': 'date'},
                format='%Y-%m-%d',
            ),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }
        input_formats = {
            'fecha_inicio': ['%Y-%m-%d'],
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['especialista'].queryset = Especialista.objects.filter(activo=True)
        self.fields['especialista'].required = True
        self.fields['servicio'].required = True
        self.fields['precio_paquete'].required = False
        if not self.is_bound and not self.instance.precio_paquete:
            self.initial['precio_paquete'] = None
        self.fields['fecha_inicio'].required = False
    def clean_precio_paquete(self):
        return self.cleaned_data.get('precio_paquete') or Decimal('0')

    def clean_pago_inicial(self):
        return self.cleaned_data.get('pago_inicial') or Decimal('0')

    def clean(self):
        limpio = super().clean()
        precio = limpio.get('precio_paquete') or Decimal('0')
        pago = limpio.get('pago_inicial') or Decimal('0')
        pagado_actual = self.instance.monto_pagado or Decimal('0')
        if pagado_actual + pago > precio:
            self.add_error('pago_inicial', 'El pago registrado supera el saldo del paquete.')
        especialista = limpio.get('especialista')
        servicio = limpio.get('servicio')
        if especialista and servicio and especialista.especialidad != servicio:
            self.add_error(
                'especialista',
                'El especialista seleccionado no corresponde al servicio del paquete.',
            )
        if (
            self.instance.pk
            and limpio.get('sesiones_total') != self.instance.sesiones_total
            and self.instance.citas.exists()
        ):
            self.add_error(
                'sesiones_total',
                'No se puede cambiar el total porque el paquete ya tiene citas agendadas. '
                'Edite primero sus citas desde el paquete.',
            )
        return limpio
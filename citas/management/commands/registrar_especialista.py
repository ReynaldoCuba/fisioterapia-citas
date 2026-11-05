from django.core.management.base import BaseCommand, CommandError

from citas.models import ESPECIALIDAD_CHOICES, Especialista


class Command(BaseCommand):
    help = 'Registra un especialista activo con una especialidad válida.'

    def add_arguments(self, parser):
        parser.add_argument('--nombres', required=True)
        parser.add_argument('--apellidos', required=True)
        parser.add_argument(
            '--especialidad',
            required=True,
            choices=[codigo for codigo, _nombre in ESPECIALIDAD_CHOICES],
        )
        parser.add_argument('--celular', default='')
        parser.add_argument(
            '--inactivo',
            action='store_true',
            help='Registra el especialista desactivado.',
        )

    def handle(self, *args, **options):
        nombres = options['nombres'].strip()
        apellidos = options['apellidos'].strip()
        if not nombres or not apellidos:
            raise CommandError('Los nombres y apellidos no pueden estar vacíos.')

        especialista = Especialista.objects.create(
            nombres=nombres,
            apellidos=apellidos,
            especialidad=options['especialidad'],
            celular=options['celular'].strip(),
            activo=not options['inactivo'],
        )
        estado = 'inactivo' if not especialista.activo else 'activo'
        self.stdout.write(
            self.style.SUCCESS(
                f'Especialista "{especialista}" registrado como {estado} '
                f'para {especialista.get_especialidad_display()}.'
            )
        )

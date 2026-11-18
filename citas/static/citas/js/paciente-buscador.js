document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-paciente-buscador]').forEach(function (contenedor) {
        const select = contenedor.querySelector('select');
        const input = contenedor.querySelector('[data-paciente-busqueda]');
        const lista = contenedor.querySelector('[data-paciente-resultados]');
        const btnLimpiar = contenedor.querySelector('[data-paciente-limpiar]');
        const modo = document.getElementById('id_paciente_mode');
        const nuevos = document.getElementById('nuevo-paciente-campos');
        const nombreNuevo = document.getElementById('id_nuevo_paciente_nombre');
        const dniNuevo = document.getElementById('id_nuevo_paciente_dni');
        if (!select || !input || !lista || !btnLimpiar) return;

        const normalizar = function (texto) {
            return (texto || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
        };
        const pacientes = Array.from(select.options)
            .filter(function (opcion) { return opcion.value; })
            .map(function (opcion) {
                const coincidencia = opcion.text.match(/^(.*) \(DNI (\d+)\)$/);
                return {
                    id: opcion.value,
                    texto: opcion.text,
                    nombre: coincidencia ? coincidencia[1] : opcion.text,
                    dni: coincidencia ? coincidencia[2] : '',
                    clave: normalizar(opcion.text),
                };
            });

        select.style.display = 'none';
        select.required = false;
        input.hidden = false;

        let activo = -1;
        let visibles = [];

        function sincronizarValidez() {
            const usaExistente = !modo || modo.value === 'existente';
            input.required = usaExistente;
            input.setCustomValidity(
                !usaExistente || select.value
                    ? ''
                    : 'Busca y selecciona un paciente de la lista.'
            );
            btnLimpiar.hidden = !input.value;
            if (nuevos) {
                nuevos.hidden = usaExistente;
            }
            if (nombreNuevo) {
                nombreNuevo.required = !usaExistente;
            }
            contenedor.hidden = !usaExistente;
        }

        function cerrar() {
            lista.hidden = true;
            input.setAttribute('aria-expanded', 'false');
            activo = -1;
        }

        function marcarActivo(indice) {
            const elementos = lista.querySelectorAll('li[data-id]');
            elementos.forEach(function (elemento, posicion) {
                elemento.classList.toggle('activo', posicion === indice);
                elemento.setAttribute('aria-selected', posicion === indice ? 'true' : 'false');
            });
            activo = indice;
            if (elementos[indice]) elementos[indice].scrollIntoView({ block: 'nearest' });
        }

        function elegir(paciente) {
            select.value = paciente.id;
            select.dispatchEvent(new Event('change', { bubbles: true }));
            input.value = paciente.texto;
            cerrar();
            sincronizarValidez();
        }

        function dibujar() {
            const terminos = normalizar(input.value).split(/\s+/).filter(Boolean);
            visibles = pacientes.filter(function (paciente) {
                return terminos.every(function (termino) {
                    return paciente.clave.indexOf(termino) !== -1;
                });
            });
            lista.innerHTML = '';

            if (!visibles.length) {
                const vacio = document.createElement('li');
                vacio.className = 'paciente-resultados-vacio';
                vacio.textContent = 'No se encontraron pacientes.';
                lista.appendChild(vacio);
            } else {
                visibles.forEach(function (paciente) {
                    const elemento = document.createElement('li');
                    elemento.dataset.id = paciente.id;
                    elemento.setAttribute('role', 'option');
                    const nombre = document.createElement('span');
                    nombre.className = 'paciente-resultado-nombre';
                    nombre.textContent = paciente.nombre;
                    elemento.appendChild(nombre);
                    if (paciente.dni) {
                        const dni = document.createElement('small');
                        dni.textContent = 'DNI ' + paciente.dni;
                        elemento.appendChild(dni);
                    }
                    elemento.addEventListener('mousedown', function (evento) {
                        evento.preventDefault();
                        elegir(paciente);
                    });
                    lista.appendChild(elemento);
                });
            }

            activo = -1;
            lista.hidden = false;
            input.setAttribute('aria-expanded', 'true');
        }

        input.addEventListener('input', function () {
            if (select.value) {
                select.value = '';
                select.dispatchEvent(new Event('change', { bubbles: true }));
            }
            sincronizarValidez();
            dibujar();
        });
        input.addEventListener('focus', dibujar);
        input.addEventListener('blur', cerrar);
        input.addEventListener('keydown', function (evento) {
            if (evento.key === 'ArrowDown') {
                evento.preventDefault();
                if (lista.hidden) dibujar();
                if (visibles.length) marcarActivo((activo + 1) % visibles.length);
            } else if (evento.key === 'ArrowUp') {
                evento.preventDefault();
                if (visibles.length) marcarActivo((activo - 1 + visibles.length) % visibles.length);
            } else if (evento.key === 'Enter' && !lista.hidden && visibles.length) {
                evento.preventDefault();
                elegir(visibles[activo >= 0 ? activo : 0]);
            } else if (evento.key === 'Escape') {
                cerrar();
            }
        });
        btnLimpiar.addEventListener('click', function () {
            input.value = '';
            select.value = '';
            select.dispatchEvent(new Event('change', { bubbles: true }));
            sincronizarValidez();
            input.focus();
        });
        if (modo) modo.addEventListener('change', sincronizarValidez);
        if (dniNuevo) {
            dniNuevo.addEventListener('input', function () {
                dniNuevo.value = dniNuevo.value.replace(/\D/g, '').slice(0, 8);
            });
        }

        const inicial = pacientes.find(function (paciente) {
            return paciente.id === select.value;
        });
        if (inicial) input.value = inicial.texto;
        sincronizarValidez();
    });
});

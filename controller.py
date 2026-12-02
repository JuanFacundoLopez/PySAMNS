from model import modelo
from view import vista
from ventanas.calibracionWin import CalibracionWin
from ventanas.generadorWin import GeneradorWin
from ventanas.configDispWin import ConfigDispWin
from ventanas.configuracionWin import ConfiguracionWin
from ventanas.programarWin import ProgramarWin
from ventanas.grabacionesWin import GrabacionesWin
import threading

from db import leer_todas_grabaciones, actualizar_estado, actualizar_info_cal
from datetime import datetime, timedelta
import os

from PyQt5.QtWidgets import QFileDialog
from pyqtgraph.Qt import QtCore
import struct
import sounddevice as sd
import soundfile as sf
# from pyaudio import PyAudio, paInt16
import pyaudio
# from scipy.fftpack import fft

import numpy as np 

import soundfile as sf
import threading
from pydub import AudioSegment

# import sys
# sys.path.append('./funciones')

from funciones.grabacionSAMNS import grabacion
from funciones.calibracionSAMNS import compute_thd
from scipy.signal import butter

# from matplotlib import pyplot as plt 
import time

from PyQt5.QtWidgets import * 

#import funciones de scipy
from scipy.io.wavfile import read as wavread

class controlador():

    def __init__(self):                             # Constructor del controlador
        self.cModel = modelo(self)                  # Conecto la referencia del modelo 
        self.cVista = vista(self)                   # Conecto la referencia de la vista 
        self.cCalWin = CalibracionWin(self,self.cVista)         # Ventana de calibración

        self.ventanas_abiertas = {
            "calibracion": None,
            "generador": None,
            "config_disp": None,
            "configuracion": None,
            "programar": None,
            "grabaciones": None,
        }
        self.signal_frec_muestreo = None
        self.frecuencia_muestreo_actual = 8000
        
        # Almacenamiento para la última grabación manual
        self.last_recording_buffer = np.array([], dtype=np.int16)
        self.last_recording_rate = 44100
        self.timer_grabacion_automatica = QtCore.QTimer()
        self.timer_grabacion_automatica.timeout.connect(self.verificar_grabaciones_programadas)
        self.timer_grabacion_automatica.start(10000)
        
        self.calibracion_final = ""

        # Estado de la señal importada desde archivo
        self.imp_signal = None            # float32 [-1, 1] a cModel.rate
        self.imp_signal_int16 = None      # int16 (misma escala que el micrófono)
        self.imp_nombre = ""
        self.imp_duracion = 0.0
        self.imp_fft_freqs = np.array([])
        self.imp_fft_db = np.array([])
        self.modo_importado = False       # Las vistas muestran la señal importada
        self.reproduciendo = False        # El archivo se está reproduciendo
        self.imp_analisis_pendiente = False  # Tras reproducir hay que recalcular el análisis completo
        self.ultima_fuente = 'microfono'  # Última adquisición en vivo: 'microfono' o 'archivo'

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update_view)
        self.msCounter = 0
        self.start_time = None  # Add start time tracking
        
        # Arrays para mantener el seguimiento de tiempos de niveles estadísticos
        self.stat_times_z = np.array([])
        self.stat_times_c = np.array([])
        self.stat_times_a = np.array([])
        self.last_stat_update_time = 0
        self.stat_update_interval = 0.1  # Actualizar estadísticas cada 100ms para una visualización más suave
        self.stat_window_size = 10  # Número de puntos para el promedio móvil
        self.stat_window = []  # Ventana para el promedio móvil
        
        #    Setear todas las ganancias en Cero
        self.device_active = False
        self.device1_name = "Nombre del dispositivo de audio"
        self.setGainZero()

        #Filtro pasa bajos
        self.rate = 44100 #evitar, se debe pasar el chunck predefinido
        self.RATE = 44100  # Agregar RATE para compatibilidad con grabacionSAMNS
        self.c = 0  # Contador para el callback
        nyq = self.rate/2
        normal_cutoff = 100 / nyq #Cutoff = 100
        (self.b, self.a) = butter(1, normal_cutoff, btype='low', analog=False)
        #self.wf_data = np.array(0)*2

        
    def setGainZero(self):                          # Seteo los valores a cero (inicialización)
        self.gainZP = 0.000000001
        self.gainZI = 0.000000001
        self.gainZF = 0.000000001
        self.gainZS = 0.000000001

        self.gainCP = 0.000000001
        self.gainCI = 0.000000001
        self.gainCF = 0.000000001
        self.gainCS = 0.000000001

        self.gainAP = 0.000000001
        self.gainAI = 0.000000001
        self.gainAF = 0.000000001
        self.gainAS = 0.000000001

        # Arreglos para filtro Z
        self.dataVectorPicoZ = np.array([])
        self.dataVectorInstZ = np.array([])
        self.dataVectorFastZ = np.array([])
        self.dataVectorSlowZ = np.array([])      

        # Arreglos para filtro C
        self.dataVectorPicoC = np.array([])
        self.dataVectorInstC = np.array([])
        self.dataVectorFastC = np.array([])
        self.dataVectorSlowC = np.array([])

        # Arreglos para filtro A
        self.dataVectorPicoA = np.array([])
        self.dataVectorInstA = np.array([])
        self.dataVectorFastA = np.array([])
        self.dataVectorSlowA = np.array([])      

        self.cModel.setNivelesA(0,0,0,0, mode='r')
        self.cModel.setNivelesC(0,0,0,0, mode='r')
        self.cModel.setNivelesZ(0,0,0,0, mode='r')

        # Contadores para calcular los estadísticos por tiempo de señal
        self.bloques_nivel = 0     # Bloques procesados desde el último reset
        self.stat_indices = []     # Índice del punto de nivel en que se calculó cada estadístico

    def _reset_estadisticos(self):
        """Vacía el historial de Leq/L01…L99 del modelo y sus tiempos."""
        for f in ('Z', 'C', 'A'):
            for nombre in ('Leq', 'L01', 'L10', 'L50', 'L90', 'L99'):
                setattr(self.cModel, f'recorder{nombre}{f}', np.empty(0))
        self.stat_times_z = np.array([])
        self.stat_times_c = np.array([])
        self.stat_times_a = np.array([])

    def _paso_stats(self):
        """Cada cuántos bloques se calculan Leq/percentiles (~stat_update_interval de señal)."""
        return max(1, int(round(self.stat_update_interval * self.cModel.rate / self.cModel.chunk)))

    def _procesar_niveles_bloque(self, normalized_data):
        """Niveles (Pico/Inst/Fast/Slow) y estadísticos de un bloque.
        Es el mismo cálculo para el micrófono, la reproducción y el análisis del archivo completo."""
        self.wf_data = normalized_data
        grabacion(self)
        self.bloques_nivel += 1
        if self.bloques_nivel % self._paso_stats() == 0:
            self.cModel.update_statistical_levels_history(self.cModel.calculate_leq_and_percentiles())
            self.stat_indices.append(len(self.cModel.recorderFastZ) - 1)

    def importSignal(self):                         # Funcion de importar señal
        # QFileDialog.getOpenFileName() sirve para abrir 
        # una ventana de windows para buscar el archivo que quiero
        SignalfileName = QFileDialog.getOpenFileName( 
                None,
                "Seleccionar archivo de audio", 
                "", 
                "Archivos de audio (*.wav);;Todos los archivos (*)"
            )
        
        # Verificar que se seleccionó un archivo
        if not SignalfileName[0]:
            print("No se seleccionó ningún archivo")
            return

        if self.reproduciendo:
            self.detenerReproduccion()

        try:
            # Leer el archivo en punto flotante [-1, 1] (respeta el nivel original)
            x, Fs = sf.read(SignalfileName[0], dtype='float64', always_2d=False)
        except Exception as e:
            QMessageBox.critical(None, "Error", f"No se pudo leer el archivo:\n{e}")
            return

        # Convertir a mono si es estéreo
        if x.ndim > 1:
            x = x.mean(axis=1)

        if len(x) < self.cModel.chunk:
            QMessageBox.warning(None, "Advertencia", "El archivo es demasiado corto para analizarlo.")
            return

        # Re-muestrear a la frecuencia del modelo para que filtros, FFT y niveles sean coherentes
        rate = int(self.cModel.rate)
        if int(Fs) != rate:
            from math import gcd
            from scipy.signal import resample_poly
            g = gcd(int(Fs), rate)
            x = resample_poly(x, rate // g, int(Fs) // g)
            print(f"Señal re-muestreada de {Fs} Hz a {rate} Hz")
        x = np.clip(x, -1.0, 1.0)

        self.imp_signal = x.astype(np.float32)                       # Para reproducir y graficar
        self.imp_signal_int16 = (x * 32767).astype(np.int16)         # Misma escala que el micrófono
        self.imp_nombre = os.path.basename(SignalfileName[0])
        self.cModel.cargar_archivo(self.imp_signal_int16)
        self.modo_importado = True

        # Análisis completo del archivo para las vistas Tiempo, Frecuencia y Nivel
        self.analisis_estatico_importado()

        self.cVista.btnReproducir.setEnabled(True)
        self.cVista.btnAnalisisCompleto.setEnabled(True)
        self.cVista.cronometroGrabacion.setText(f"{len(x) / rate:.2f} s ")
        self.graficarImportada()

    # ------------------------------------------------------------------
    # Señal importada: estado, análisis estático y reproducción
    # ------------------------------------------------------------------
    def hay_archivo_importado(self):
        data = getattr(self, 'imp_signal_int16', None)
        return data is not None and len(data) > 0

    def vista_estatica_importada(self):
        """True cuando hay una señal importada que se muestra completa (no reproduciéndose)."""
        return getattr(self, 'modo_importado', False) and not getattr(self, 'reproduciendo', False)

    def _tiempo_nivel_transcurrido(self):
        """Duración (s) que representa el eje X del gráfico de nivel."""
        if self.vista_estatica_importada():
            return self.imp_duracion
        if self.reproduciendo:
            return self.cModel.archivo_pos / self.cModel.rate
        if not hasattr(self, 'start_time') or self.start_time is None:
            return 0.0
        return time.time() - self.start_time

    def analisis_estatico_importado(self):
        """Procesa todo el archivo importado chunk a chunk (como si fuera el micrófono)
        para obtener niveles vs tiempo, estadísticos y espectro de todo el archivo."""
        data_i16 = self.imp_signal_int16
        rate = self.cModel.rate
        chunk = self.cModel.chunk
        n_chunks = len(data_i16) // chunk
        self.imp_duracion = len(data_i16) / rate
        self.imp_analisis_pendiente = False

        QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            # Reset de niveles y estadísticos
            self.setGainZero()
            self._reset_estadisticos()
            self.cModel.reset_historial_espectral(maxlen=None)

            # Espectro promedio con ventanas largas para buena resolución en frecuencia
            n_fft = 8192 if len(data_i16) >= 8192 else chunk
            potencia_acum = None
            n_ventanas = 0

            for i in range(n_chunks):
                bloque = data_i16[i * chunk:(i + 1) * chunk]
                # Niveles y estadísticos (mismo cálculo que en vivo)
                self._procesar_niveles_bloque(bloque.astype(np.float32) / (32767.0 / 2))
                # Historial de bandas para barras estadísticas
                freqs_c, db_c = self.cModel.calculate_fft(bloque)
                self.cModel._update_z_history(freqs_c, db_c)

            for ini in range(0, len(data_i16) - n_fft + 1, n_fft):
                freqs, db = self.cModel.calculate_fft(data_i16[ini:ini + n_fft])
                potencia = 10 ** (np.asarray(db) / 10.0)
                potencia_acum = potencia if potencia_acum is None else potencia_acum + potencia
                n_ventanas += 1
            if n_ventanas > 0:
                self.imp_fft_freqs = np.asarray(freqs)
                self.imp_fft_db = 10 * np.log10(np.maximum(potencia_acum / n_ventanas, 1e-12))
            else:
                self.imp_fft_freqs, self.imp_fft_db = np.array([]), np.array([])

            # Señal completa (y su versión ponderada A/C) para el gráfico de tiempo
            self.cModel.setFs(rate)
            self.cModel.setSignalData(self.imp_signal)
        finally:
            QApplication.restoreOverrideCursor()

    def probar_frecuencias_entrada(self, device_index, lista_frecuencias, canales=1):
        from funciones.consDisp import probar_frecuencias_entrada
        return probar_frecuencias_entrada(device_index, lista_frecuencias, canales)

    def graficarImportada(self):                    # Funcion para graficar señales importadas desde archivos .wav
        """Grafica la señal importada completa en la vista activa (Tiempo, Frecuencia o Nivel)."""
        if not self.hay_archivo_importado():
            return
        if self.imp_analisis_pendiente:
            # Venimos de una reproducción: recuperar el análisis del archivo completo
            self.analisis_estatico_importado()
            self.cVista.cronometroGrabacion.setText(f"{self.imp_duracion:.2f} s ")
        vista = self.cVista
        import pyqtgraph as pg

        if vista.btnTiempo.isChecked():
            # Tiempo: forma de onda completa, eje X en segundos
            data = self.cModel.getSignalData('Z')
            if data is None or len(data) == 0:
                return
            x = np.arange(len(data)) / self.cModel.rate
            # Reducir puntos conservando picos (envolvente min/max)
            x, data = vista._decimar_envolvente(x, data)

            # Quitar la línea de la reproducción/grabación en vivo para que no se superponga
            if hasattr(vista, 'plot_line'):
                vista.plot_line.setData([], [])
            vista.ptdomEspect.setData([], [])
            for nombre in ('ptNivZSlow', 'ptNivZFast', 'ptNivZInst', 'ptNivZPico'):
                if hasattr(vista, nombre):
                    getattr(vista, nombre).setData([], [])

            # Al iniciar la app el gráfico se limpia después de crear ptdomTiempo, por lo que
            # la curva puede no estar agregada: sin esto la señal no se ve hasta cambiar de vista
            if vista.ptdomTiempo not in vista.waveform1.listDataItems():
                vista.waveform1.addItem(vista.ptdomTiempo)

            color = vista.default_color_tiempo
            if hasattr(vista, 'colorTiempo'):
                color = vista.get_color_str(vista.colorTiempo)
            vista.ptdomTiempo.setPen(pg.mkPen(color=color, width=2))
            vista.ptdomTiempo.setData(x, data)

            data_min, data_max = float(np.min(data)), float(np.max(data))
            margen = (data_max - data_min) * 0.1 or 0.1
            vista.waveform1.setYRange(data_min - margen, data_max + margen, padding=0)
            vista.waveform1.setXRange(x[0], x[-1], padding=0)
            vista.waveform1.setTitle(f'Señal importada: {self.imp_nombre}')

        elif vista.btnFrecuencia.isChecked():
            # Frecuencia: espectro promedio de todo el archivo (línea) o
            # estadísticos por banda de todo el archivo (barras)
            freqs, db = self.imp_fft_freqs, self.imp_fft_db
            if len(freqs) == 0:
                return
            tipo = getattr(vista, 'var_tipoGraficoEspectro', '')
            if tipo not in ("Barras-octavas", "Barras-tercios"):
                # La ponderación A/C/Z la aplica update_plot (igual que en vivo).
                # Reiniciar el autoescalado acumulado del espectro
                for attr in ('fft_ymin', 'fft_ymax'):
                    if hasattr(vista, attr):
                        delattr(vista, attr)
            vacio = np.zeros(self.cModel.chunk)
            vista.update_plot(1, vacio, vacio, vacio, vacio, self.imp_nombre, [], freqs, db)

        elif vista.btnNivel.isChecked():
            # Nivel: niveles vs tiempo de todo el archivo (get_nivel_data usa imp_duracion)
            vacio = np.zeros(self.cModel.chunk)
            vista.update_plot(1, vacio, vacio, vacio, vacio, self.imp_nombre, [], [], [])
            vista.waveform1.setXRange(0, max(self.imp_duracion, 0.1), padding=0)

    def datos_ultima_senal_vivo(self):
        """Señal (int16) y frecuencia de la última adquisición en vivo: la parte
        reproducida del archivo importado o la última grabación del micrófono."""
        if self.ultima_fuente == 'archivo' and self.hay_archivo_importado():
            return self.imp_signal_int16[:self.cModel.archivo_pos], self.cModel.rate
        return self.last_recording_buffer, self.last_recording_rate

    def mostrarAnalisisCompleto(self):
        """Muestra el análisis del archivo importado completo en la vista activa
        (por ejemplo después de reproducirlo o de grabar con el micrófono)."""
        if not self.hay_archivo_importado() or self.reproduciendo or self.cVista.btngbr.isChecked():
            return
        if not self.modo_importado or self.imp_analisis_pendiente:
            # Una grabación o reproducción sobrescribió niveles y señal del modelo
            self.imp_analisis_pendiente = True
        self.modo_importado = True
        if self.cVista.btnTiempo.isChecked():
            self.cVista.ventanaTiempo()     # Limpia el gráfico y llama a graficarImportada
        elif self.cVista.btnFrecuencia.isChecked():
            self.cVista.ventanaFrecuencia()
        else:
            self.cVista.ventanaNivel()

    def iniciarReproduccion(self):
        """Reproduce la señal importada por el dispositivo de salida y la analiza en vivo."""
        if not self.hay_archivo_importado():
            self.cVista.editar_botonReproducir(False)
            return
        if self.cVista.btngbr.isChecked():
            # No se puede reproducir mientras se graba desde el micrófono
            self.cVista.editar_botonReproducir(False)
            return

        self.reproduciendo = True
        self.modo_importado = True
        self.ultima_fuente = 'archivo'
        self.reset_all_data()
        self.cModel.reset_historial_espectral()
        # Quitar la forma de onda estática: en reproducción la dibuja update_plot
        self.cVista.ptdomTiempo.setData([], [])
        for attr in ('fft_ymin', 'fft_ymax'):
            if hasattr(self.cVista, attr):
                delattr(self.cVista, attr)

        # Audio: usar el dispositivo de salida seleccionado (o el predeterminado)
        dispositivo = self.cModel.getDispositivoSalidaActual()
        try:
            sd.play(self.imp_signal, int(self.cModel.rate), device=dispositivo)
        except Exception as e:
            print(f"[WARN] No se pudo reproducir en el dispositivo {dispositivo}: {e}. Usando el predeterminado.")
            try:
                sd.play(self.imp_signal, int(self.cModel.rate))
            except Exception as e2:
                QMessageBox.warning(None, "Error de audio", f"No se pudo reproducir el archivo:\n{e2}")
                self.reproduciendo = False
                self.cVista.editar_botonReproducir(False)
                return

        # Análisis: el modelo entrega el archivo chunk a chunk sincronizado con el audio
        self.cModel.iniciar_reproduccion_archivo()
        self.device_active = True
        self.cVista.editar_botonReproducir(True)
        self.timer.start(30)

    def detenerReproduccion(self):
        """Detiene la reproducción dejando el gráfico tal como quedó al terminar.
        El análisis del archivo completo se recalcula recién cuando se lo vuelve a
        mostrar (cambio de vista, filtro o checkbox)."""
        try:
            sd.stop()
        except Exception:
            pass
        self.timer.stop()
        self.cModel.detener_reproduccion_archivo()
        self.device_active = False
        self.reproduciendo = False
        self.cVista.editar_botonReproducir(False)
        # La reproducción sobrescribió niveles y señal del modelo: marcar para recalcular
        self.imp_analisis_pendiente = True

    def graficar(self):                             # Funcion para graficar las señales (grabación en tiempo real)
        # Con una señal importada (sin reproducir) se muestra el análisis del archivo completo
        if self.vista_estatica_importada():
            self.graficarImportada()
            return
        print(f"DEBUG: Función graficar llamada")
        print(f"DEBUG: btnTiempo.isChecked(): {self.cVista.btnTiempo.isChecked()}")
        print(f"DEBUG: btnFrecuencia.isChecked(): {self.cVista.btnFrecuencia.isChecked()}")
        print(f"DEBUG: btnNivel.isChecked(): {self.cVista.btnNivel.isChecked()}")
        
        if self.cVista.btnTiempo.isChecked():
            # Tiempo
            if self.cVista.r0.isChecked():
                data = self.cModel.getSignalData('A')
                x = np.arange(len(data))
                self.cVista.ptdomTiempo.setData(x, data)
            elif self.cVista.r1.isChecked():
                data = self.cModel.getSignalData('C')
                x = np.arange(len(data))
                self.cVista.ptdomTiempo.setData(x, data)
            elif self.cVista.r2.isChecked():
                data = self.cModel.getSignalData('Z')
                x = np.arange(len(data))
                self.cVista.ptdomTiempo.setData(x, data)

        elif self.cVista.btnFrecuencia.isChecked():
            # Espectro
            rate = getattr(self.cModel, "rate", None)
            if rate is None or rate <= 0:
                return

            if self.cVista.r0.isChecked():
                yf_data = self.cModel.getSignalFrec('A')
            elif self.cVista.r1.isChecked():
                yf_data = self.cModel.getSignalFrec('C')
            elif self.cVista.r2.isChecked():
                yf_data = self.cModel.getSignalFrec('Z')
            else:
                yf_data = np.array([])

            # Protegernos contra desajustes de tamaño entre X e Y:
            # usamos siempre la longitud real de los datos de espectro.
            if yf_data is not None and len(yf_data) > 0:
                f = np.linspace(0, int(rate / 2), len(yf_data))
                self.cVista.ptdomEspect.setData(f, yf_data)

        elif self.cVista.btnNivel.isChecked():
            print("DEBUG: Entrando en sección de nivel")
            # Nivel - Crear eje de tiempo real basado en la frecuencia de muestreo
            # Obtener datos del modelo
            nivelesZ = self.cModel.getNivelesZ()
            dataVectorPicoZ = nivelesZ['pico']
            dataVectorInstZ = nivelesZ['inst']
            dataVectorFastZ = nivelesZ['fast']
            dataVectorSlowZ = nivelesZ['slow']
            
            nivelesC = self.cModel.getNivelesC()
            dataVectorPicoC = nivelesC['pico']
            dataVectorInstC = nivelesC['inst']
            dataVectorFastC = nivelesC['fast']
            dataVectorSlowC = nivelesC['slow']

            nivelesA = self.cModel.getNivelesA()
            dataVectorPicoA = nivelesA['pico']
            dataVectorInstA = nivelesA['inst']
            dataVectorFastA = nivelesA['fast']
            dataVectorSlowA = nivelesA['slow']
            
            print(f"DEBUG: Datos obtenidos - Z: {len(dataVectorPicoZ)}, C: {len(dataVectorPicoC)}, A: {len(dataVectorPicoA)}")
            
            # Crear eje de tiempo real sincronizado
            # Usar el tiempo de inicio real pero con intervalos consistentes
            timeNivelData = np.array([])  # Initialize timeNivelData as empty array
            try:

                # Obtener el tiempo real transcurrido desde el inicio
                if self.reproduciendo:
                    # Reproducción de archivo: el eje sigue la posición dentro del archivo
                    elapsed_real_time = self._tiempo_nivel_transcurrido()
                    if len(dataVectorPicoZ) > 1:
                        timeNivelData = np.arange(len(dataVectorPicoZ)) * (elapsed_real_time / len(dataVectorPicoZ))
                    else:
                        timeNivelData = np.array([elapsed_real_time])
                elif hasattr(self.cModel, 'start_time') and self.cModel.start_time is not None:

                    elapsed_real_time = time.time() - self.cModel.start_time
                    # Calcular el intervalo de tiempo promedio por muestra de nivel
                    if len(dataVectorPicoZ) > 1:
                        
                        time_interval = elapsed_real_time / len(dataVectorPicoZ)
                        timeNivelData = np.arange(len(dataVectorPicoZ)) * time_interval
                    else:
                        
                        timeNivelData = np.array([elapsed_real_time])
            except Exception as e:
                print(f"DEBUG: Error en cálculo de tiempo: {e}")
                # Fallback al método basado en chunks
                chunk_duration = self.cModel.chunk / self.cModel.rate
                timeNivelData = np.arange(len(dataVectorPicoZ)) * chunk_duration
        
            #print(f"DEBUG: Tiempo real usado - {len(timeNivelData)} puntos, rango: {timeNivelData[0]:.2f}s - {timeNivelData[-1]:.2f}s" if len(timeNivelData) > 0 else "DEBUG: No hay datos de tiempo")
            
            # Solo graficar si hay datos
            if len(timeNivelData) > 0:
                print(f"DEBUG: Hay {len(timeNivelData)} puntos de tiempo")
                print(f"DEBUG: Checkboxes Z - Pico: {self.cVista.cbNivPicoZ.isChecked()}, Inst: {self.cVista.cbNivInstZ.isChecked()}, Fast: {self.cVista.cbNivFastZ.isChecked()}, Slow: {self.cVista.cbNivSlowZ.isChecked()}")
                print(f"DEBUG: Datos Z - Pico: {len(dataVectorPicoZ)}, Inst: {len(dataVectorInstZ)}, Fast: {len(dataVectorFastZ)}, Slow: {len(dataVectorSlowZ)}")
                if len(dataVectorFastZ) > 0:
                    print(f"DEBUG: Valores Fast Z: {dataVectorFastZ}")
                if len(dataVectorSlowZ) > 0:
                    print(f"DEBUG: Valores Slow Z: {dataVectorSlowZ}")
                
                # Ajustar el rango del eje X automáticamente: mostrar todo desde el inicio
                max_time = timeNivelData[-1] if len(timeNivelData) > 0 else 10
                min_time = 0.0
                self.cVista.waveform1.setXRange(min_time, max_time, padding=0)

                
                # Ajustar el rango del eje Y automáticamente basado en los datos
                all_data = []
                if self.cVista.cbNivPicoZ.isChecked() and len(dataVectorPicoZ) > 0:
                    all_data.extend(dataVectorPicoZ)
                if self.cVista.cbNivInstZ.isChecked() and len(dataVectorInstZ) > 0:
                    all_data.extend(dataVectorInstZ)
                if self.cVista.cbNivFastZ.isChecked() and len(dataVectorFastZ) > 0:
                    all_data.extend(dataVectorFastZ)
                if self.cVista.cbNivSlowZ.isChecked() and len(dataVectorSlowZ) > 0:
                    all_data.extend(dataVectorSlowZ)
                
                if len(all_data) > 0:
                    min_db = min(all_data)
                    max_db = max(all_data)
                    # Agregar margen de 5 dB arriba y abajo para el nuevo rango
                    y_min = min_db - 5
                    y_max = max_db + 5
                    self.cVista.waveform1.setYRange(y_min, y_max, padding=0)
                
                # ***********************************
                # LÓGICA DE OCULTACIÓN APLICADA A TODOS LOS 12 NIVELES TEMPORALES
                # ***********************************

                # Vista de filtro Z
                # Z - Pico
                if self.cVista.cbNivPicoZ.isChecked() and len(dataVectorPicoZ) > 0:             
                    self.cVista.ptNivZPico.setData(timeNivelData, dataVectorPicoZ)
                else:
                    self.cVista.ptNivZPico.setData([], []) # Ocultar si está desmarcado
                # Z - Impulsivo
                if self.cVista.cbNivInstZ.isChecked() and len(dataVectorInstZ) > 0:
                    self.cVista.ptNivZInst.setData(timeNivelData, dataVectorInstZ)
                else:
                    self.cVista.ptNivZInst.setData([], []) # Ocultar si está desmarcado
                # Z - Rápido
                if self.cVista.cbNivFastZ.isChecked() and len(dataVectorFastZ) > 0:
                    print(f"DEBUG FAST Z: Graficando {len(timeNivelData)} puntos, datos: {dataVectorFastZ}")
                    print(f"DEBUG FAST Z: Plot object: {self.cVista.ptNivZFast}")
                    self.cVista.ptNivZFast.setData(timeNivelData, dataVectorFastZ)
                    print(f"DEBUG FAST Z: setData llamado")
                else:
                    self.cVista.ptNivZFast.setData([], []) # Ocultar si está desmarcado
                # Z - Lento
                if self.cVista.cbNivSlowZ.isChecked() and len(dataVectorSlowZ) > 0:
                    print(f"DEBUG SLOW Z: Graficando {len(timeNivelData)} puntos, datos: {dataVectorSlowZ}")
                    print(f"DEBUG SLOW Z: Plot object: {self.cVista.ptNivZSlow}")
                    self.cVista.ptNivZSlow.setData(timeNivelData, dataVectorSlowZ)
                    print(f"DEBUG SLOW Z: setData llamado")
                else:
                    self.cVista.ptNivZSlow.setData([], []) # Ocultar si está desmarcado

                # Vista de filtro C
                # C - Pico
                if self.cVista.cbNivPicoC.isChecked() and len(dataVectorPicoC) > 0:
                    self.cVista.ptNivCPico.setData(timeNivelData, dataVectorPicoC)
                else:
                    self.cVista.ptNivCPico.setData([], []) # Ocultar si está desmarcado
                # C - Impulsivo
                if self.cVista.cbNivInstC.isChecked() and len(dataVectorInstC) > 0:
                    self.cVista.ptNivCInst.setData(timeNivelData, dataVectorInstC)
                else:
                    self.cVista.ptNivCInst.setData([], []) # Ocultar si está desmarcado
                # C - Rápido
                if self.cVista.cbNivFastC.isChecked() and len(dataVectorFastC) > 0:
                    self.cVista.ptNivCFast.setData(timeNivelData, dataVectorFastC)
                else:
                    self.cVista.ptNivCFast.setData([], []) # Ocultar si está desmarcado
                # C - Lento
                if self.cVista.cbNivSlowC.isChecked() and len(dataVectorSlowC) > 0:
                    self.cVista.ptNivCSlow.setData(timeNivelData, dataVectorSlowC)
                else:
                    self.cVista.ptNivCSlow.setData([], []) # Ocultar si está desmarcado

                # Vista de filtro A
                # A - Pico
                if self.cVista.cbNivPicoA.isChecked() and len(dataVectorPicoA) > 0:
                    self.cVista.ptNivAPico.setData(timeNivelData, dataVectorPicoA)
                else:
                    self.cVista.ptNivAPico.setData([], []) # Ocultar si está desmarcado
                # A - Impulsivo
                if self.cVista.cbNivInstA.isChecked() and len(dataVectorInstA) > 0:
                    self.cVista.ptNivAInst.setData(timeNivelData, dataVectorInstA)
                else:
                    self.cVista.ptNivAInst.setData([], []) # Ocultar si está desmarcado
                # A - Rápido
                if self.cVista.cbNivFastA.isChecked() and len(dataVectorFastA) > 0:
                    self.cVista.ptNivAFast.setData(timeNivelData, dataVectorFastA)
                else:
                    self.cVista.ptNivAFast.setData([], []) # Ocultar si está desmarcado
                # A - Lento
                if self.cVista.cbNivSlowA.isChecked() and len(dataVectorSlowA) > 0:
                    self.cVista.ptNivASlow.setData(timeNivelData, dataVectorSlowA)
                else:
                    self.cVista.ptNivASlow.setData([], []) # Ocultar si está desmarcado

                # Forzar el repintado del widget para que los cambios sean visibles
                self.cVista.waveform1.replot()
                
    def get_nivel_data(self):
        """Obtiene los datos de nivel del modelo y los prepara para la vista"""
        # Obtener datos del modelo
        nivelesZ = self.cModel.getNivelesZ()
        pico_z = nivelesZ['pico']
        inst_z = nivelesZ['inst']
        fast_z = nivelesZ['fast']
        slow_z = nivelesZ['slow']
        inst_min_z = nivelesZ['inst_min']
        inst_max_z = nivelesZ['inst_max']
        fast_min_z = nivelesZ['fast_min']
        fast_max_z = nivelesZ['fast_max']
        slow_min_z = nivelesZ['slow_min']
        slow_max_z = nivelesZ['slow_max']

        nivelesC = self.cModel.getNivelesC()
        pico_c = nivelesC['pico']
        inst_c = nivelesC['inst']
        fast_c = nivelesC['fast']
        slow_c = nivelesC['slow']
        inst_min_c = nivelesC['inst_min']
        inst_max_c = nivelesC['inst_max']
        fast_min_c = nivelesC['fast_min']
        fast_max_c = nivelesC['fast_max']
        slow_min_c = nivelesC['slow_min']
        slow_max_c = nivelesC['slow_max']

        nivelesA = self.cModel.getNivelesA()
        pico_a = nivelesA['pico']
        inst_a = nivelesA['inst']
        fast_a = nivelesA['fast']
        slow_a = nivelesA['slow']
        inst_min_a = nivelesA['inst_min']
        inst_max_a = nivelesA['inst_max']
        fast_min_a = nivelesA['fast_min']
        fast_max_a = nivelesA['fast_max']
        slow_min_a = nivelesA['slow_min']
        slow_max_a = nivelesA['slow_max']
        
        # Obtener el tiempo real transcurrido desde el inicio
        current_time = time.time()
        estatico = self.vista_estatica_importada()
        if estatico or self.reproduciendo:
            # Señal importada: el tiempo es el del archivo (completo o posición de reproducción)
            elapsed_real_time = self._tiempo_nivel_transcurrido()
        elif not hasattr(self, 'start_time') or self.start_time is None:
            self.start_time = current_time
            elapsed_real_time = 0.0
        else:
            elapsed_real_time = current_time - self.start_time

        # Los estadísticos (Leq, L01…L99) se calculan por bloque de señal en
        # _procesar_niveles_bloque (igual en vivo, reproducción y archivo completo).
        # Acá solo se ubican en el eje X con la misma escala de tiempo que los niveles.
        n_niv = len(pico_z)
        intervalo_niv = elapsed_real_time / n_niv if n_niv > 1 else 0.0
        stat_t = np.asarray(self.stat_indices, dtype=float) * intervalo_niv
        self.stat_times_z = stat_t[:len(self.cModel.recorderLeqZ)]
        self.stat_times_c = stat_t[:len(self.cModel.recorderLeqC)]
        self.stat_times_a = stat_t[:len(self.cModel.recorderLeqA)]

        # Crear eje de tiempo usando el tiempo real transcurrido
        try:
            # Calcular el intervalo de tiempo promedio por muestra de nivel
            if len(pico_z) > 1:
                time_interval = elapsed_real_time / len(pico_z)
                tiempos = np.arange(len(pico_z)) * time_interval
            else:
                tiempos = np.array([elapsed_real_time])
        except Exception as e:
            print(f"DEBUG: Error en cálculo de tiempo en get_nivel_data: {e}")
            # Fallback al método anterior si hay error
            chunk_duration = self.cModel.chunk / self.cModel.rate
            tiempos = np.arange(len(pico_z)) * chunk_duration
        
        # Función auxiliar para crear estructura de datos estadísticos con tiempos
        def create_stat_data(values, times):
            if len(values) == 0:
                return {}
            return {
                'data': np.array(values),
                'times': np.array(times[:len(values)])  # Asegurar que los tiempos coincidan con los datos
            }
            
        # Organizar datos en estructura para la vista
        niveles_z = {
            'pico': pico_z,
            'inst': inst_z,
            'inst_min': inst_min_z,
            'inst_max': inst_max_z,
            'fast': fast_z,
            'fast_min': fast_min_z,
            'fast_max': fast_max_z,
            'slow': slow_z,
            'slow_min': slow_min_z,
            'slow_max': slow_max_z,
            # Estructura de datos estadísticos con sus propios tiempos
            'leq': create_stat_data(self.cModel.recorderLeqZ, self.stat_times_z),
            'l01': create_stat_data(self.cModel.recorderL01Z, self.stat_times_z),
            'l10': create_stat_data(self.cModel.recorderL10Z, self.stat_times_z),
            'l50': create_stat_data(self.cModel.recorderL50Z, self.stat_times_z),
            'l90': create_stat_data(self.cModel.recorderL90Z, self.stat_times_z),
            'l99': create_stat_data(self.cModel.recorderL99Z, self.stat_times_z)
        }
        
        niveles_c = {
            'pico': pico_c,
            'inst': inst_c,
            'inst_min': inst_min_c,
            'inst_max': inst_max_c,
            'fast': fast_c,
            'fast_min': fast_min_c,
            'fast_max': fast_max_c,
            'slow': slow_c,
            'slow_min': slow_min_c,
            'slow_max': slow_max_c,
            # Estructura de datos estadísticos con sus propios tiempos
            'leq': create_stat_data(self.cModel.recorderLeqC, self.stat_times_c),
            'l01': create_stat_data(self.cModel.recorderL01C, self.stat_times_c),
            'l10': create_stat_data(self.cModel.recorderL10C, self.stat_times_c),
            'l50': create_stat_data(self.cModel.recorderL50C, self.stat_times_c),
            'l90': create_stat_data(self.cModel.recorderL90C, self.stat_times_c),
            'l99': create_stat_data(self.cModel.recorderL99C, self.stat_times_c)
        }
        
        niveles_a = {
            'pico': pico_a,
            'inst': inst_a,
            'inst_min': inst_min_a,
            'inst_max': inst_max_a,
            'fast': fast_a,
            'fast_min': fast_min_a,
            'fast_max': fast_max_a,
            'slow': slow_a,
            'slow_min': slow_min_a,
            'slow_max': slow_max_a,
            # Estructura de datos estadísticos con sus propios tiempos
            'leq': create_stat_data(self.cModel.recorderLeqA, self.stat_times_a),
            'l01': create_stat_data(self.cModel.recorderL01A, self.stat_times_a),
            'l10': create_stat_data(self.cModel.recorderL10A, self.stat_times_a),
            'l50': create_stat_data(self.cModel.recorderL50A, self.stat_times_a),
            'l90': create_stat_data(self.cModel.recorderL90A, self.stat_times_a),
            'l99': create_stat_data(self.cModel.recorderL99A, self.stat_times_a)
        }
    
        return tiempos, niveles_z, niveles_c, niveles_a

    def callback(self, in_data, frame_count, time_info, status):    # Stream de audio
        in_data = struct.unpack( "f"*frame_count, in_data )
        #To keep this function fast, just copy out to samples_rx
        self.wf_data = np.array(in_data)*2
        
        if self.c < 20:
            self.wf_data = np.zeros(1024)+0.001
        else:
            if self.c < 100:
                self.wf_data = np.ones(1024)
            else:
                self.wf_data = np.zeros(1024)+0.001

        self.c+=1
        # Procesar los datos de audio
        self.grabar()
        return (self.wf_data.tobytes(), pyaudio.paContinue)

    def grabar(self):                               # Monitoreo en tiempo real
        grabacion(self)
        self.graficar()

    def reset_all_data(self):
        """Detiene los temporizadores, los flujos y restablece todos los datos en el controlador, el modelo y la vista."""
        # Detener procesos
        self.timer.stop()
        if getattr(self.cModel, 'stream', None) is not None and self.cModel.stream.is_active():
            self.cModel.stream.stop_stream()
        
        self.device_active = False

        # Restablecer datos del controlador
        self.setGainZero()
        self.start_time = None
        self.msCounter = 0
        self.last_stat_update_time = 0
        self.stat_times_z = np.array([])
        self.stat_times_c = np.array([])
        self.stat_times_a = np.array([])

        # Restablecer datos del modelo
        self.cModel.setNivelesZ(mode='r')
        self.cModel.setNivelesC(mode='r')
        self.cModel.setNivelesA(mode='r')
        self.cModel.buffer = []
        self.cModel.normalized_all = []
        self.cModel.times = []
        self.cModel.start_time = None
        
        # Reset statistical levels
        self.cModel.recorderLeqZ = np.empty(0)
        self.cModel.recorderL01Z = np.empty(0)
        self.cModel.recorderL10Z = np.empty(0)
        self.cModel.recorderL50Z = np.empty(0)
        self.cModel.recorderL90Z = np.empty(0)
        self.cModel.recorderL99Z = np.empty(0)
        
        self.cModel.recorderLeqC = np.empty(0)
        self.cModel.recorderL01C = np.empty(0)
        self.cModel.recorderL10C = np.empty(0)
        self.cModel.recorderL50C = np.empty(0)
        self.cModel.recorderL90C = np.empty(0)
        self.cModel.recorderL99C = np.empty(0)
        
        self.cModel.recorderLeqA = np.empty(0)
        self.cModel.recorderL01A = np.empty(0)
        self.cModel.recorderL10A = np.empty(0)
        self.cModel.recorderL50A = np.empty(0)
        self.cModel.recorderL90A = np.empty(0)
        self.cModel.recorderL99A = np.empty(0)

        # Actualizar la vista
        self.cVista.cronometroGrabacion.setText("0:00 s")
        self.graficar()
        
    def dalePlay(self):                            # Comunicacion con la Vista
        if self.cVista.btngbr.isChecked() == False:
            # Acción de DETENER: 
            # 1. Guardar el buffer actual para permitir exportarlo
            try:
                print(f"DEBUG: Deteniendo grabación. Verificando buffer...")
                if hasattr(self.cModel, 'buffer'):
                    print(f"DEBUG: self.cModel.buffer tiene {len(self.cModel.buffer)} chunks")
                    if self.cModel.buffer:
                        self.last_recording_buffer = np.concatenate(self.cModel.buffer)
                        self.last_recording_rate = self.cModel.rate
                        print(f"DEBUG: Buffer guardado. Tamaño final: {len(self.last_recording_buffer)}")
                        self.cVista.btnGuardar.setEnabled(True)
                    else:
                        print("DEBUG: Buffer está vacío (list empty)")
                        self.last_recording_buffer = np.array([], dtype=np.int16)
                        self.cVista.btnGuardar.setEnabled(False)
                else:
                    print("DEBUG: no attribute buffer")
                    self.last_recording_buffer = np.array([], dtype=np.int16)
                    self.cVista.btnGuardar.setEnabled(False)
            except Exception as e:
                print(f"Error al guardar buffer temporal: {e}")
                self.cVista.btnGuardar.setEnabled(False)

            # 2. detiene todo y resetea.
            self.reset_all_data()
        else:
            # Sin dispositivo de entrada no se puede iniciar el monitoreo
            if getattr(self.cModel, 'stream', None) is None:
                self.cVista.btngbr.setChecked(False)
                QMessageBox.warning(
                    self.cVista,
                    "Sin dispositivo de entrada",
                    "No hay un dispositivo de entrada de audio disponible.\n\n"
                    "Conecte un micrófono y selecciónelo en "
                    "'Configuración de dispositivos'."
                )
                return
            # Acción de INICIAR: resetea todo y comienza de nuevo.
            print("DEBUG: Iniciando grabación.")
            # La grabación en vivo reemplaza lo que muestran las vistas (el archivo queda cargado para reproducirlo)
            self.modo_importado = False
            self.ultima_fuente = 'microfono'
            self.cVista.btnGuardar.setEnabled(False)
            self.last_recording_buffer = np.array([], dtype=np.int16)
            
            self.reset_all_data()
            self.timer.start(30) 
            self.device_active = True
            self.cModel.stream.start_stream()

    def guardar_grabacion_manual(self):
        """Guarda la última grabación manual en un archivo .wav"""
        if self.last_recording_buffer.size == 0:
            QMessageBox.warning(None, "Advertencia", "No hay grabación disponible para guardar.")
            return

        try:
            # Abrir diálogo para guardar archivo
            options = QFileDialog.Options()
            fileName, _ = QFileDialog.getSaveFileName(
                None,
                "Guardar grabación",
                f"grabacion_manual_{datetime.now().strftime('%Y%m%d_%H%M%S')}.wav",
                "Archivos WAV (*.wav);;Todos los archivos (*)",
                options=options
            )

            if fileName:
                # Guardar el archivo usando soundfile
                sf.write(fileName, self.last_recording_buffer, self.last_recording_rate, subtype='PCM_16')
                
                QMessageBox.information(None, "Éxito", f"Grabación guardada correctamente en:\n{fileName}")
                print(f"[INFO] Grabación manual guardada en: {fileName}")
        except Exception as e:
            QMessageBox.critical(None, "Error", f"No se pudo guardar el archivo:\n{str(e)}")
            print(f"[ERROR] Falló al guardar grabación manual: {e}")

    def update_view(self):                           # Cronometro
         # Actualizar dispositivo 1 si está activo
        if self.device_active and getattr(self.cModel, 'stream', None) is not None:
            try:
                # Micrófono: un bloque por actualización. Reproducción: todos los bloques
                # (de tamaño fijo) que ya sonaron, para seguir sincronizado con el audio.
                if self.reproduciendo:
                    n_bloques = self.cModel.chunks_pendientes_archivo()
                    if n_bloques is None:   # Fin de la señal importada
                        self.detenerReproduccion()
                        return
                else:
                    n_bloques = 1

                ultimo = None
                for _ in range(n_bloques):
                    audio_data = self.cModel.get_audio_data()
                    if audio_data is None:
                        break
                    # Check if we got valid data
                    if not (audio_data and len(audio_data) >= 7):  # Ensure we have all expected return values
                        continue
                    current_data1, all_data1, norm_current1, norm_all1, times1, fft_freqs1, fft_db1 = audio_data
                    if len(current_data1) == 0:  # Verify we have data to process
                        continue
                    # Normalizar (escala del equipo, ±2 a fondo de escala)
                    normalized_data = current_data1.astype(np.float32) / (32767.0/2)
                    # Niveles y estadísticos en todas las vistas (no solo en "Nivel"),
                    # así coinciden con el análisis del archivo completo
                    self._procesar_niveles_bloque(normalized_data)
                    ultimo = audio_data

                if ultimo is not None:
                    current_data1, all_data1, norm_current1, norm_all1, times1, fft_freqs1, fft_db1 = ultimo

                    # Calcular FFT con parámetros configurados (o del modelo si no están configurados)
                    # Prioridad: valores configurados en ventana de gráfico → valores del modelo (dispositivo)
                    fft_rate = getattr(self.cVista, 'var_fft_rate', None) or self.cModel.rate
                    fft_n_samples = getattr(self.cVista, 'var_fft_n_samples', None) or self.cModel.chunk
                    fft_freqs, fft_db = self.cModel.calculate_fft(current_data1, rate=fft_rate, n_samples=fft_n_samples)

                    # Actualizar la vista (solo con el último bloque procesado)
                    self.cVista.update_plot(1, current_data1, all_data1, norm_current1, norm_all1,
                                         self.device1_name, times1, fft_freqs, fft_db)

                    if self.cVista.btnNivel.isChecked():
                        self.graficar()

            except Exception as e:
                print(f"Error al actualizar dispositivo 1: {e}")
                self.device_active = False
        else:
            print("No se inicio grabacion")

        if self.start_time is None:
            self.start_time = time.time()
            self.times = []  # Resetear el tiempo cuando se inicia un nuevo stream

        current_time = time.time()
        time_diff = current_time - self.start_time
        if self.reproduciendo:
            time_diff = self._tiempo_nivel_transcurrido()  # Posición dentro del archivo
        time_diff_str = f"{time_diff:.2f}"
        self.cVista.cronometroGrabacion.setText(time_diff_str + ' s ')

    def calRelativaAFondoDeEscala(self):
        """
        Calibración relativa a fondo de escala:
        Genera tonos de 1kHz variando amplitud de 0.1 a 1.0,
        mide THD en la captura y se detiene cuando THD > 1%.
        """
        import numpy as np
        import pyaudio
        import time

        # --- 1. Verificación de dispositivos ---
        try:
            input_device_index = self.cModel.getDispositivoActual()
            output_device_index = self.cModel.getDispositivoSalidaActual()
            if output_device_index is None:
                QMessageBox.warning(
                    self.ventanas_abiertas["calibracion"],
                    "Error de Dispositivo",
                    "No se ha seleccionado un dispositivo de salida."
                )
                return False
            self.cModel.last_cal_method = 'automatica'
        except Exception as e:
            QMessageBox.warning(
                self.ventanas_abiertas["calibracion"],
                "Error de Dispositivo",
                f"Error al obtener dispositivos: {str(e)}"
            )
            return False

        # --- 2. Parámetros ---
        fs = getattr(self.cModel, 'rate', self.RATE)
        duracion = 1.0  # segundos por paso
        amplitudes = np.arange(0.1, 1, 0.1)
        freq = 1000
        umbral_thd = 1.0  # 1 %
        frames_per_buffer = 1024

        # --- 3. Inicializar PyAudio ---
        p = pyaudio.PyAudio()
        try:
            output_stream = p.open(format=pyaudio.paFloat32, channels=1, rate=fs,
                                output=True, output_device_index=output_device_index,
                                frames_per_buffer=frames_per_buffer)
        except Exception as e:
            QMessageBox.warning(
                self.ventanas_abiertas["calibracion"],
                "Error de Audio",
                f"No se pudo abrir el dispositivo de salida: {str(e)}"
            )
            return False
        # --- 4. Variables de calibración ---
        ultima_amp_valida, ultimo_thd, ultimo_nivel = None, None, None

        # --- 5. Función auxiliar: calcular THD ---
        def compute_thd(signal, fs, f0=1000, harmonics=10, side_bins=1):
            """
            Muestra fundamental, armónicos y THD (%).
            - Ventana Hann con normalización coherente.
            - Integra ±side_bins alrededor de cada armónico.
            """
            n = len(signal)
            if n == 0:
                print("Señal vacía."); return
            window = np.hanning(n)
            coherent_gain = np.sum(window) / n
            S = np.fft.rfft(signal * window)
            freqs = np.fft.rfftfreq(n, 1.0/fs)

            # Magnitud normalizada a amplitud pico ≈ amplitud temporal de la senoidal
            mag = np.abs(S) * (2.0 / (n * coherent_gain))  # equiv. a 2/sum(window)

            # Fundamental (bin más cercano a f0)
            idx_f0 = int(np.argmin(np.abs(freqs - f0)))
            # Integramos ±side_bins alrededor del pico
            lo = max(0, idx_f0 - side_bins); hi = min(len(mag)-1, idx_f0 + side_bins)
            fund_amp = np.sqrt(np.sum(mag[lo:hi+1]**2))
            fund_freq = freqs[idx_f0]
            fund_amp = max(fund_amp, 1e-15)  # evitar div/0

            print(f"Fundamental: {fund_freq:.2f} Hz -> {fund_amp:.6f}")

            harm_amps = []
            for h in range(2, harmonics+1):
                target = h * f0
                if target >= fs/2:
                    break
                idx = int(np.argmin(np.abs(freqs - target)))
                lo = max(0, idx - side_bins); hi = min(len(mag)-1, idx + side_bins)
                a = np.sqrt(np.sum(mag[lo:hi+1]**2))
                f = freqs[idx]
                dBc = 20.0*np.log10(max(a,1e-15)/fund_amp)
                harm_amps.append(a)
                print(f"Armónico {h}: {f:.2f} Hz -> {a:.6f}  ({dBc:.1f} dBc)")

            if harm_amps:
                thd = np.sqrt(np.sum(np.array(harm_amps)**2)) / fund_amp
            else:
                thd = 0.0
            print(f"THD: {thd*100:.4f} %\n")
            return thd*100

        # --- 6. Bucle de calibración ---
        try:
            # Asegurar que el stream del modelo esté activo para capturar
            try:
                if hasattr(self.cModel, 'stream') and not self.cModel.stream.is_active():
                    self.cModel.stream.start_stream()
            except Exception:
                pass
            for amp in amplitudes:
                # Generar señal
                t = np.linspace(0, duracion, int(fs*duracion), endpoint=False)
                signal = (amp * np.sin(2*np.pi*freq*t)).astype(np.float32)

                # Reproducir
                output_stream.write(signal.tobytes())

                # Capturar
                grabacion_data = np.array([], dtype=np.float32)
                try:
                    while (len(grabacion_data)/fs) < duracion :
                        audio_data = self.cModel.get_audio_data()
                        # Aceptar tuplas de 7 u 8 elementos, tomar el primer elemento como current_data
                        if isinstance(audio_data, (list, tuple)) and len(audio_data) >= 7:
                            current_data = audio_data[0]
                            if len(current_data) > 0:
                                normalized_chunk = current_data.astype(np.float32) / (32767.0 / 2)
                                grabacion_data = np.concatenate((grabacion_data, normalized_chunk), axis=0)
                except Exception as e:
                    print(f"Error al capturar audio: {e}")
                time.sleep(0.01)  # Pequeña pausa

                # Calcular métricas
                if grabacion_data.size == 0:
                    print("Señal vacía.")
                    thd = 100.0
                    rms = 0.0
                else:
                    thd = compute_thd(grabacion_data, fs, f0=freq)
                    rms = np.sqrt(np.mean(grabacion_data**2))
                nivel_dbfs = 20*np.log10(rms) if rms > 0 else -np.inf

                print(f"Amplitud: {amp:.1f}, THD: {thd:.3f}%, Nivel: {nivel_dbfs:.2f} dBFS")

                if thd < umbral_thd:
                    ultima_amp_valida, ultimo_thd, ultimo_nivel = amp, thd, nivel_dbfs
                else:
                    print("THD superó el 1%, deteniendo calibración.")
                    break

                time.sleep(0.2)

        except Exception as e:
            print(f"Error durante calibración: {e}")
            return False

        finally:
            output_stream.stop_stream()
            output_stream.close()
            # Detener el stream del modelo si lo iniciamos aquí
            try:
                if hasattr(self.cModel, 'stream') and self.cModel.stream.is_active():
                    self.cModel.stream.stop_stream()
            except Exception:
                pass
            p.terminate()

        # --- 7. Resultados ---
        if ultima_amp_valida is not None:
            cal_db = 20*np.log10(max(1e-6, ultima_amp_valida))
            self.cModel.setCalibracionAutomatica(cal_db)
            self.cModel.set_calibracion_offset_spl(cal_db)

            self.ventanas_abiertas["calibracion"].txtValorRef.setText(f"{cal_db:.2f}")
            QMessageBox.information(
                self.ventanas_abiertas["calibracion"],
                "Calibración Exitosa",
                f"Amplitud: {ultima_amp_valida:.2f}\n"
                f"THD: {ultimo_thd:.3f}%\n"
                f"Nivel: {ultimo_nivel:.2f} dBFS\n"
                f"Offset: {cal_db:.2f} dB"
            )
            self.calibracion_final = "Calibración Automatica"
            return True
        else:
            QMessageBox.warning(
                self.ventanas_abiertas["calibracion"],
                "Error de Calibración",
                "No se pudo completar la calibración. Verifique la conexión del micrófono."
            )
            return False

    def establecer_ruta_archivo_calibracion(self, ruta):
        """Guarda la ruta del archivo de calibración en el modelo."""
        self.cModel.set_ruta_archivo_calibracion(ruta)
        print(f"Ruta de archivo de calibración establecida en: {ruta}")

    def leer_audio_calibracion(self, ref_level):
        """Lee el archivo de audio de referencia y calcula el nivel RMS."""
        try:
            ruta = self.cModel.get_ruta_archivo_calibracion()
            if not ruta:
                QMessageBox.warning(
                    self.ventanas_abiertas["calibracion"],
                    "Archivo no encontrado",
                    "Por favor, seleccione un archivo de referencia .wav primero."
                )
                return False, False, False

            # Leer el archivo de audio
            data, samplerate = sf.read(ruta, dtype='float32')
            QMessageBox.information(
                    self.ventanas_abiertas["calibracion"],
                    "Leyendo archivo",
                    "Por favor espere, leyendo archivo de referencia..."
                )
            # Si el audio es estéreo, pasarlo a mono promediando canales
            if data.ndim > 1:
                data = np.mean(data, axis=1)

            # Calcular el nivel RMS en dBSPL
            rms = np.sqrt(np.mean(data**2))
            rms_db = 20 * np.log10(rms/0.00002)  # Evitar log(0)
            #calcular dBFS
            rms_dbfs = 20 * np.log10(rms/1.0)
            
            # Calcular el factor de calibración
            cal = ref_level - rms_db

            #calcular offset
            offset = ref_level - rms_dbfs

            return rms_db, cal, offset
        except Exception as e:
            print(f"Error al calcular el nivel RMS: {e}")
            QMessageBox.warning(self.ventanas_abiertas["calibracion"], "Error", f"Error al calcular el nivel RMS: {e}")
            return False, False, False

    def calFuenteReferenciaInterna(self):
        #Obtener valor de referencia
        try:
            valor_ref_str = self.ventanas_abiertas["calibracion"].txtValorRefExterna.text()
            print(f"DEBUG: Valor de referencia ingresado: '{valor_ref_str}'")
            valor_ref_str_cleaned = valor_ref_str.strip()
            if not valor_ref_str_cleaned:
                raise ValueError("El valor de referencia no puede estar vacío.")
            
            valor_para_float = valor_ref_str_cleaned.replace(',', '.')
            print(f"DEBUG: Valor después de limpiar y reemplazar comas: '{valor_para_float}'")
            
            ref_level = float(valor_para_float)
            print(f"DEBUG: Valor convertido a float exitosamente: {ref_level}")
            self.cModel.last_cal_method = 'relativa'

        except (ValueError, AttributeError) as e:
            print(f"DEBUG: Error al convertir a float. EXCEPCIÓN: {e}")
            QMessageBox.warning(self.ventanas_abiertas["calibracion"], "Error de Entrada", "Por favor, ingrese un valor de referencia numérico válido.")
            return
            
        try:
            #Calcular calibración
            rms_db, cal, offset = self.leer_audio_calibracion(ref_level)
            if not rms_db or not cal or not offset:
                return
            
            # Guardar el factor de calibración
            self.cModel.setCalibracionAutomatica(cal)

            # Guardar el offset en el modelo
            self.cModel.set_calibracion_offset_spl(offset)
            
            # # Actualizar la UI
            # self.cVista.txtValorRef.setText(f"{cal:.2f}")
            
            # Mostrar mensaje de éxito
            QMessageBox.information(
                self.ventanas_abiertas["calibracion"],
                "Calibración Exitosa",
                f"Calibración relativa completada.\n\n"
                f"Nivel de referencia: {ref_level:.2f} dB\n"
                f"Nivel medido: {rms_db:.2f} dB\n"
                f"Factor de ajuste: {cal:.2f} dB"
            )
            self.calibracion_final = "Calibración Relativa"
        
        except Exception as e:
            error_msg = f"Error durante la calibración: {str(e)}"
            print(error_msg)
            QMessageBox.critical(self.ventanas_abiertas["calibracion"], "Error de Calibración", error_msg)

    def calFuenteCalibracionExterna(self):
        try:
            valor_ref_str = self.ventanas_abiertas["calibracion"].txtValorRef.text()
            print(f"DEBUG: Valor de referencia ingresado: '{valor_ref_str}'")
            valor_ref_str_cleaned = valor_ref_str.strip()
            if not valor_ref_str_cleaned:
                raise ValueError("El valor de referencia no puede estar vacío.")
            
            valor_para_float = valor_ref_str_cleaned.replace(',', '.')
            print(f"DEBUG: Valor después de limpiar y reemplazar comas: '{valor_para_float}'")
            
            ref_level = float(valor_para_float)
            print(f"DEBUG: Valor convertido a float exitosamente: {ref_level}")
            self.cModel.last_cal_method = 'externa'

        except (ValueError, AttributeError) as e:
            print(f"DEBUG: Error al convertir a float. EXCEPCIÓN: {e}")
            QMessageBox.warning(self.ventanas_abiertas["calibracion"], "Error de Entrada", "Por favor, ingrese un valor de referencia numérico válido.")
            return

        # Obtener dispositivos de entrada y salida seleccionados
        try:
            input_device_index = self.cModel.getDispositivoActual()
            output_device_index = self.cModel.getDispositivoSalidaActual()
            
            if output_device_index is None:
                QMessageBox.warning(self.ventanas_abiertas["calibracion"], "Error de Dispositivo", "No se ha seleccionado un dispositivo de salida.")
                return
        except Exception as e:
            QMessageBox.warning(self.ventanas_abiertas["calibracion"], "Error de Dispositivo", f"Error al obtener dispositivos: {str(e)}")
            return

        # Parámetros de la señal
        frecuencia = 1000  # 1 kHz
        frecuencia_muestreo = self.RATE  # 44.1 kHz, estándar de audio
        duracion = 3  # 3 segundos
        amplitud = 0.8  # Amplitud normalizada (reducida para evitar distorsión)
        frames_per_buffer = 512

        # Generar el arreglo de tiempos
        t = np.linspace(0, duracion, int(frecuencia_muestreo * duracion), endpoint=False)

        # Generar la onda senoidal
        onda_senoidal = amplitud * np.sin(2 * np.pi * frecuencia * t)

        try:
            # Iniciar la captura de audio
            self.cModel.stream.start_stream()
            
            # Reproducir la onda con sounddevice (no bloqueante) para permitir captura concurrente
            print(f"Reproduciendo tono de {frecuencia} Hz en dispositivo {output_device_index}")
            try:
                import sounddevice as sd  # Asegurar disponibilidad local
            except Exception:
                raise RuntimeError("El backend de reproducción 'sounddevice' no está disponible.")
            sd.play(onda_senoidal.astype(np.float32), samplerate=frecuencia_muestreo,
                    device=output_device_index, blocking=False)
            
            # Capturar audio durante la reproducción
            captured_audio = []
            start_time = time.time()
            
            while time.time() - start_time < duracion + 0.5:  # Añadir 0.5s extra
                try:
                    audio_data = self.cModel.get_audio_data()
                    if audio_data and len(audio_data) >= 7:
                        current_data, _, _, _, _, _, _ = audio_data
                        if len(current_data) > 0:
                            # Convertir a float32 y normalizar (-1.0 a 1.0)
                            normalized_data = current_data.astype(np.float32) / (32767.0/2)
                            captured_audio.extend(normalized_data)
                    time.sleep(0.01)  # Pequeña pausa para no saturar el CPU
                except Exception as e:
                    print(f"Error durante la captura de audio: {e}")
                    break
            
            # Asegurar fin de reproducción y cerrar captura
            try:
                sd.wait()
            except Exception:
                pass
            self.cModel.stream.stop_stream()
            
            if not captured_audio:
                raise ValueError("No se capturó audio. Verifique la conexión del micrófono.")
                
            # Convertir a array de numpy
            captured_audio = np.array(captured_audio)
            
            # Calcular el nivel RMS en dBSPL
            rms = np.sqrt(np.mean(captured_audio**2))
            rms_db = 20 * np.log10(rms/0.00002)  # Evitar log(0)
            #calcular dBFS
            rms_dbfs = 20 * np.log10(rms/1.0)
            
            # Calcular el factor de calibración
            cal = ref_level - rms_db

            #calcular offset
            offset = ref_level - rms_dbfs
            
            print(f"Nivel de referencia: {ref_level} dB")
            print(f"Nivel RMS medido: {rms_db:.2f} dB")
            print(f"Nivel RMS medido a fondo de escala: {rms_dbfs:.2f} dB")
            print(f"Factor de calibración: {cal:.2f} dB")
            
            # Guardar el factor de calibración
            self.cModel.setCalibracionAutomatica(cal)

            # Guardar el offset en el modelo
            self.cModel.set_calibracion_offset_spl(offset)

            
            # # Actualizar la UI
            # self.cVista.txtValorRef.setText(f"{cal:.2f}")
            
            # Mostrar mensaje de éxito
            QMessageBox.information(
                self.ventanas_abiertas["calibracion"],
                "Calibración Exitosa",
                f"Calibración relativa completada.\n\n"
                f"Nivel de referencia: {ref_level:.2f} dB\n"
                f"Nivel medido: {rms_db:.2f} dBSPL\n"
                f"Nivel medido a fondo de escala: {rms_dbfs:.2f} dBFS\n"
                f"Factor de ajuste: {cal:.2f} dB"
            )
            self.calibracion_final = "Calibración Externa"
            
        except Exception as e:
            error_msg = f"Error durante la calibración: {str(e)}"
            print(error_msg)
            QMessageBox.critical(self.ventanas_abiertas["calibracion"], "Error de Calibración", error_msg)

    def actualizar_limite_desde_fs(self, fs):
        self.frecuencia_muestreo_actual = fs
    
    def set_frecuencia_muestreo_actual(self, fs):
        self.frecuencia_muestreo_actual = fs
    
    def get_frecuencia_muestreo_actual(self):
        return self.frecuencia_muestreo_actual
    
    def abrir_calibracion(self):
        if self.ventanas_abiertas["calibracion"] is None:
            self.ventanas_abiertas["calibracion"] = CalibracionWin(self, self.cVista)
        self.ventanas_abiertas["calibracion"].showNormal()
        self.ventanas_abiertas["calibracion"].raise_()
        self.ventanas_abiertas["calibracion"].activateWindow()

    def abrir_generador(self):
        if self.ventanas_abiertas["generador"] is None:
            self.ventanas_abiertas["generador"] = GeneradorWin(self)
        self.ventanas_abiertas["generador"].showNormal()
        self.ventanas_abiertas["generador"].raise_()
        self.ventanas_abiertas["generador"].activateWindow()

    def mostrar_aviso_sin_audio(self):
        """Avisa que no hay entrada de audio y ofrece abrir la configuración de dispositivos."""
        mensaje = QMessageBox(self.cVista)
        mensaje.setWindowTitle("Sin dispositivo de entrada")
        mensaje.setIcon(QMessageBox.Warning)
        mensaje.setText("No se detectó ningún dispositivo de entrada de audio.")
        mensaje.setInformativeText(
            "La aplicación puede usarse, pero no podrá monitorear ni grabar "
            "hasta que conecte un micrófono o seleccione una entrada válida.\n\n"
            "Si trabaja por Escritorio Remoto, habilite 'Grabar desde este equipo' "
            "en la configuración de audio de la conexión."
        )
        if getattr(self.cModel, 'audio_error', None):
            mensaje.setDetailedText(f"Detalle técnico:\n{self.cModel.audio_error}")
        boton_config = mensaje.addButton("Abrir configuración", QMessageBox.ActionRole)
        mensaje.addButton("Continuar sin audio", QMessageBox.AcceptRole)
        mensaje.exec_()
        if mensaje.clickedButton() is boton_config:
            self.abrir_config_disp()

    def abrir_config_disp(self):
        if self.ventanas_abiertas["config_disp"] is None:
            if self.ventanas_abiertas["calibracion"] is not None:
                config_disp = ConfigDispWin(self, self.ventanas_abiertas["calibracion"])
            else:
                config_disp = ConfigDispWin(self, None)
            self.ventanas_abiertas["config_disp"] = config_disp

            # ✅ Guardamos la instancia, no la señal
            self.config_disp_instancia = config_disp
            self.config_disp_instancia.frecuenciaMuestreoCambiada.connect(self.set_frecuencia_muestreo_actual)

        self.ventanas_abiertas["config_disp"].showNormal()
        self.ventanas_abiertas["config_disp"].raise_()
        self.ventanas_abiertas["config_disp"].activateWindow()

    def abrir_configuracion(self):
        if self.ventanas_abiertas["configuracion"] is None:
            config_win = ConfiguracionWin(self.cVista, self)
            self.ventanas_abiertas["configuracion"] = config_win

            # ✅ Conectamos desde la instancia real, no señal suelta
            if hasattr(self, "config_disp_instancia"):
                self.config_disp_instancia.frecuenciaMuestreoCambiada.connect(
                    config_win.actualizarLimiteXMaxEspectro
                )

        self.ventanas_abiertas["configuracion"].showNormal()
        self.ventanas_abiertas["configuracion"].raise_()
        self.ventanas_abiertas["configuracion"].activateWindow()

    def abrir_programar(self):
        if self.ventanas_abiertas["programar"] is None:
            self.ventanas_abiertas["programar"] = ProgramarWin(self)
        self.ventanas_abiertas["programar"].showNormal()
        self.ventanas_abiertas["programar"].raise_()
        self.ventanas_abiertas["programar"].activateWindow()
        
    def abrir_grabaciones(self):
        if self.ventanas_abiertas["grabaciones"] is None:
            self.ventanas_abiertas["grabaciones"] = GrabacionesWin(self)
        self.ventanas_abiertas["grabaciones"].showNormal()
        self.ventanas_abiertas["grabaciones"].raise_()
        self.ventanas_abiertas["grabaciones"].activateWindow()

    def aceptar_calibracion(self):
        # Asegurarse de que la calibración esté activa
        self.cModel.activar_calibracion(True)
        
        # Forzar la actualización de la UI para mostrar los valores calibrados
        self.update_view()
        
        # Cerrar la ventana de calibración
        if "calibracion" in self.ventanas_abiertas and self.ventanas_abiertas["calibracion"]:
            self.ventanas_abiertas["calibracion"].close()
            self.ventanas_abiertas["calibracion"] = None
        
        # Mostrar mensaje de que la calibración se aplicó exitosamente
        QMessageBox.information(
            self.cVista,
            "Éxito",
            "Calibración aplicada correctamente."
        )
        print("Calibración aplicada correctamente")
            
    def verificar_grabaciones_programadas(self):
        ahora = datetime.now()
        registros = leer_todas_grabaciones()
        for registro in registros:
            id_reg, fecha_ini, hora_ini, fecha_fin, hora_fin, duracion, ext, estado, ruta = registro
            if estado == "Pendiente":
                fecha_hora_inicio = datetime.strptime(f"{fecha_ini} {hora_ini}", "%Y-%m-%d %H:%M:%S")
                fecha_hora_fin = datetime.strptime(f"{fecha_fin} {hora_fin}", "%Y-%m-%d %H:%M:%S")
                if fecha_hora_inicio <= ahora <= fecha_hora_inicio + timedelta(seconds=10):  # margen de 10s
                    #print(f"[INFO] Iniciando grabación automática: {id_reg}")
                    self.iniciar_grabacion_automatica(id_reg, duracion, ruta, ext)
    
    def iniciar_grabacion_automatica(self, id_reg, duracion_str, ruta, ext):
        try:
            if getattr(self.cModel, 'stream', None) is None:
                print(f"[ERROR] No hay dispositivo de entrada de audio; se omite la grabación {id_reg}")
                return
            print(f"[DEBUG] Duración original: '{duracion_str}'")
            duracion_str = duracion_str.strip()
            if "d" in duracion_str:
                partes = duracion_str.split("d")
                duracion_str = partes[-1].strip()
            partes = duracion_str.split(":")
            partes = [p.strip() for p in partes if p.strip()]
            while len(partes) < 3:
                partes.insert(0, "0")
            h, m, s = map(int, partes)
            duracion_seg = h * 3600 + m * 60 + s
            print(f"[DEBUG] Duración en segundos: {duracion_seg}")
            nombre_archivo = f"grabacion_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{ext}"
            path_completo = os.path.join(ruta, nombre_archivo)

            self._grabacion_automatica_info = {
                "id_reg": id_reg,
                "path_completo": path_completo,
                "ext": ext
            }
            print(f"[DEBUG] Iniciando grabación automática: {id_reg}")

            # --- Guardar información de calibración y dispositivo en la BD ---
            try:
                cal_tipo = self.calibracion_final
                cal_offset = getattr(self.cModel, 'offset_calibracion_spl', None)
                cal_factor = getattr(self.cModel, 'offset_calibracion_spl', None)  # si tiene otro valor, ajustar
                cal_ruta = getattr(self.cModel, 'ruta_archivo_calibracion', None)

                # Dispositivo de entrada
                disp_ent_idx = self.cModel.getDispositivoActual()
                disp_ent_nombre = None
                try:
                    nombres_ent = self.cModel.getDispositivosEntrada('nombre')
                    indices_ent = self.cModel.getDispositivosEntrada('indice')
                    if disp_ent_idx is not None and disp_ent_idx in indices_ent:
                        disp_ent_nombre = nombres_ent[indices_ent.index(disp_ent_idx)]
                except Exception:
                    disp_ent_nombre = None

                # Dispositivo de salida
                disp_sal_idx = self.cModel.getDispositivoSalidaActual()
                disp_sal_nombre = None
                try:
                    nombres_sal = self.cModel.getDispositivosSalida('nombre')
                    indices_sal = self.cModel.getDispositivosSalida('indice')
                    if disp_sal_idx is not None and disp_sal_idx in indices_sal:
                        disp_sal_nombre = nombres_sal[indices_sal.index(disp_sal_idx)]
                except Exception:
                    disp_sal_nombre = None

                actualizar_info_cal(
                    id_registro=id_reg,
                    cal_tipo=cal_tipo,
                    cal_offset=cal_offset,
                    cal_factor=cal_factor,
                    cal_ruta=cal_ruta,
                    disp_entrada_nombre=disp_ent_nombre,
                    disp_entrada_indice=disp_ent_idx,
                    disp_salida_nombre=disp_sal_nombre,
                    disp_salida_indice=disp_sal_idx
                )
                file_dst = os.path.join(os.environ['USERPROFILE'], ruta, nombre_archivo)
                with open(file_dst, 'w') as archivo:
                    archivo.write(f"La grabación {ruta} se realizó con la siguiente configuración:\n")
                    if cal_tipo== None:
                        cal_tipo = "No calibrado"
                    archivo.write(f"Calibración tipo: {cal_tipo}\n")
                    if cal_offset != None:
                        archivo.write(f"Calibración offset: {cal_offset}\n")
                    if cal_factor != None:
                        archivo.write(f"Calibración factor: {cal_factor}\n")
                    if cal_ruta != None:
                        archivo.write(f"Calibración ruta: {cal_ruta}\n")
                    archivo.write(f"Dispositivo entrada: {disp_ent_nombre} (Índice: {disp_ent_idx})\n")
                    archivo.write(f"Dispositivo salida: {disp_sal_nombre} (Índice: {disp_sal_idx})\n")
                print(f"[DEBUG] Información de calibración y dispositivo guardada para registro {id_reg}")
            except Exception as e:
                print(f"[WARN] No se pudo actualizar info de calibración/dispositivo en BD: {e}")

            actualizar_estado(id_reg, "realizada")
            self.cVista.btngbr.setChecked(True)
            self.dalePlay()
            if not self.timer.isActive():
                self.timer.start(30)
            print(f"[DEBUG] Grabación automática iniciada: {id_reg}")

            # Lanzar el hilo de grabación
            threading.Thread(
                target=self.grabar_audio_automatica1,
                args=(path_completo, duracion_seg, ext),
                daemon=True
            ).start()

            # Detener la grabación visual y lógica después del tiempo
            QtCore.QTimer.singleShot(
                duracion_seg * 1000,
                lambda: self.detener_grabacion_automatica(id_reg)
            )

        except Exception as e:
            print(f"[ERROR] Error al iniciar grabación automática: {e}")
       
    def detener_grabacion_automatica(self, id_reg):
        print(f"[DEBUG] Deteniendo grabación automática: {id_reg}")
        self.cVista.btngbr.setChecked(False)
        self.dalePlay()  # Esto hace el reset 
    
        import pyaudio
    
    def grabar_audio_automatica(self, path_completo, duracion_seg, ext):
        print(f"[DEBUG] Grabando audio automática en hilo: {path_completo} ({duracion_seg}s)")
        buffer = []
        try:
            # Abre un stream propio
            p = pyaudio.PyAudio()
            rate = self.cModel.rate
            chunk = self.cModel.chunk
            device_index = self.cModel.device_index  # Ajusta según tu modelo
    
            stream = p.open(format=pyaudio.paInt16,
                            channels=1,
                            rate=rate,
                            input=True,
                            input_device_index=device_index,
                            frames_per_buffer=chunk)
    
            total_frames = int(rate * duracion_seg)
            frames_grabados = 0
    
            while frames_grabados < total_frames:
                data = stream.read(chunk, exception_on_overflow=False)
                buffer.append(data)
                frames_grabados += chunk
    
            stream.stop_stream()
            stream.close()
            p.terminate()
    
            # Concatenar y guardar
            audio_data = b''.join(buffer)
            audio_np = np.frombuffer(audio_data, dtype=np.int16)
    
            if ext.lower() == "wav":
                sf.write(path_completo, audio_np, rate, subtype='PCM_16')
                print(f"[INFO] Archivo WAV guardado en: {path_completo}")
            elif ext.lower() == "mp3":
                try:
                    from pydub import AudioSegment
                    audio_segment = AudioSegment(
                        audio_np.tobytes(),
                        frame_rate=rate,
                        sample_width=2,
                        channels=1
                    )
                    audio_segment.export(path_completo, format="mp3")
                    print(f"[INFO] Archivo MP3 guardado en: {path_completo}")
                except ImportError:
                    print("[ERROR] pydub no está instalado. No se puede guardar como MP3.")
            else:
                print(f"[ERROR] Extensión no soportada: {ext}")
    
        except Exception as e:
            print(f"[ERROR] Error en grabación automática en hilo: {e}") 
    
    def grabar_audio_automatica1(self, ruta, duracion_seg, extension):
        """
        Graba directamente a disco durante `duracion_seg` segundos en el archivo `ruta`.
        Puede ser .wav o .mp3 según `extension`.
        """
        print(f"[INFO] Iniciando grabación automática directa a disco: {ruta} ({duracion_seg}s)")

        ruta_wav = ruta if extension == ".wav" else ruta.replace(".mp3", "_temp.wav")
        os.makedirs(os.path.dirname(ruta_wav), exist_ok=True)

        formato = pyaudio.paInt16
        rate = self.cModel.rate
        chunk = self.cModel.chunk
        canales = 1
        device_index = self.cModel.device_index

        p = pyaudio.PyAudio()
        try:
            stream = p.open(format=formato,
                            channels=canales,
                            rate=rate,
                            input=True,
                            input_device_index=device_index,
                            frames_per_buffer=chunk)
        except Exception as e:
            print(f"[ERROR] No se pudo abrir el stream de audio: {e}")
            return

        tiempo_inicio = time.time()
        try:
            with sf.SoundFile(ruta_wav, mode='w', samplerate=rate, channels=canales, subtype='PCM_16') as f:
                while time.time() - tiempo_inicio < duracion_seg:
                    data = stream.read(chunk, exception_on_overflow=False)
                    f.write(np.frombuffer(data, dtype=np.int16))
        except Exception as e:
            print(f"[ERROR] Durante la grabación: {e}")
        finally:
            stream.stop_stream()
            stream.close()
            p.terminate()

        # Si se pidió .mp3, convertir
        if extension == ".mp3":
            try:
                from pydub import AudioSegment
                audio = AudioSegment.from_wav(ruta_wav)
                audio.export(ruta, format="mp3")
                os.remove(ruta_wav)
                print(f"[INFO] Grabación convertida a MP3: {ruta}")
            except Exception as e:
                print(f"[ERROR] Fallo la conversión a MP3: {e}")
                return

        print(f"[INFO] Grabación automática finalizada y guardada en: {ruta}")

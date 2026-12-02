#from chunk import Chunk
from funciones import consDisp
import numpy as np
import pyaudio
import time
from funciones.filtPond import filtA, filtC, filtFrecA, filtFrecC
from scipy.fftpack import fft
from collections import deque


class modelo:
    def __init__(self, Controller, rate=44100, chunk=1024, device_index=None):          # Constructor del modelo
        self.mController = Controller
        dispEn, dispEnIndice, dispSal, dispSalIndice, dispEnRate = consDisp.consDisp()
        self.dispEn = dispEn
        self.dispEnIndice = dispEnIndice
        self.dispSal = dispSal
        self.dispSalIndice = dispSalIndice
        self.dispEnRate = dispEnRate
        
        #para ponere valorea a las frecuencias
        self.modo_espectro = "lineal"  # Puede ser: "lineal", "octava", "tercio"
        self.ultimas_bandas = None
        self.ultimos_niveles = None

        #Valores de niveles con filtro Z
        self.recorderPicoZ = np.empty(0)
        self.recorderInstZ = np.empty(0)
        self.recorderFastZ = np.empty(0)
        self.recorderSlowZ = np.empty(0)
        self.recorderInstZ_min = np.empty(0)
        self.recorderInstZ_max = np.empty(0)
        self.recorderFastZ_min = np.empty(0)
        self.recorderFastZ_max = np.empty(0)
        self.recorderSlowZ_min = np.empty(0)
        self.recorderSlowZ_max = np.empty(0)

        #Valores de niveles con filtro C
        self.recorderPicoC = np.empty(0)
        self.recorderInstC = np.empty(0)
        self.recorderFastC = np.empty(0)
        self.recorderSlowC = np.empty(0)
        self.recorderInstC_min = np.empty(0)
        self.recorderInstC_max = np.empty(0)
        self.recorderFastC_min = np.empty(0)
        self.recorderFastC_max = np.empty(0)
        self.recorderSlowC_min = np.empty(0)
        self.recorderSlowC_max = np.empty(0)

        #Valores de niveles con filtro A
        self.recorderPicoA = np.empty(0)
        self.recorderInstA = np.empty(0)
        self.recorderFastA = np.empty(0)
        self.recorderSlowA = np.empty(0)
        self.recorderInstA_min = np.empty(0)
        self.recorderInstA_max = np.empty(0)
        self.recorderFastA_min = np.empty(0)
        self.recorderFastA_max = np.empty(0)
        self.recorderSlowA_min = np.empty(0)
        self.recorderSlowA_max = np.empty(0)

        # Arrays para almacenar valores históricos de niveles estadísticos
        # Filtro Z
        self.recorderLeqZ = np.empty(0)
        self.recorderL01Z = np.empty(0)
        self.recorderL10Z = np.empty(0)
        self.recorderL50Z = np.empty(0)
        self.recorderL90Z = np.empty(0)
        self.recorderL99Z = np.empty(0)
        
        # Filtro C
        self.recorderLeqC = np.empty(0)
        self.recorderL01C = np.empty(0)
        self.recorderL10C = np.empty(0)
        self.recorderL50C = np.empty(0)
        self.recorderL90C = np.empty(0)
        self.recorderL99C = np.empty(0)
        
        # Filtro A
        self.recorderLeqA = np.empty(0)
        self.recorderL01A = np.empty(0)
        self.recorderL10A = np.empty(0)
        self.recorderL50A = np.empty(0)
        self.recorderL90A = np.empty(0)
        self.recorderL99A = np.empty(0)

        self.SignalFrecA = np.empty(0)
        self.SignalFrecC = np.empty(0)
        self.SignalFrecZ = np.empty(0)
        self.signaldataA = np.empty(0)
        self.signaldataC = np.empty(0)
        self.signaldataZ = np.empty(0)

        self.Fs = rate

        # Atributos para calibración relativa
        self.ruta_archivo_calibracion = None
        self.offset_calibracion_spl = 0.0
        self.calibracion_activa = False

        # --------------------Codigo Yamili-------------------------
        self.rate = rate
        self.chunk = chunk
        self.device_index = device_index  # Guardar el device_index original
        self.device_index_salida = 0  # Dispositivo de salida por defecto
        self.format = pyaudio.paInt16
        self.channels = 1
        self.normalized_all = []
        # Limitar a 100 chunks (aproximadamente 2.3 segundos a 44100Hz)
        self.max_chunks = 10000
        self.buffer = []
        self.start_time = None  # Add start time tracking
        self.times = []  # Add times array to track timestamps

        # Fuente de audio desde archivo importado (reproducción)
        self.archivo_data = np.empty(0, dtype=np.int16)  # Señal importada (int16, mono, a self.rate)
        self.archivo_pos = 0          # Posición (muestra) de lectura actual
        self.archivo_t0 = None        # Instante (time.time()) de inicio de la reproducción
        self.fuente_archivo = False   # True mientras se reproduce el archivo importado

        # Valores de referencia para normalización y dB
        self.max_int16 = 32767/2
        self.reference = 1.0  # Referencia para dB (1.0 = 0dB)

        self.recorderL90Z = np.array([])
        self.recorderL99Z = np.array([])
        
        # Historial para percentiles espectrales (Z-weighted)
        self.history_octaves_Z = deque(maxlen=1000)
        self.history_thirds_Z = deque(maxlen=1000)
        # Para cachear las frecuencias centrales
        self.history_bands_oct = None
        self.history_bands_ter = None

        # Almacenamiento para espectros ponderados en tiempo (Fast/Slow/Peak)
        self.current_fast_oct_Z = None
        self.current_slow_oct_Z = None
        self.current_peak_oct_Z = None
        self.current_fast_ter_Z = None
        self.current_slow_ter_Z = None
        self.current_peak_ter_Z = None
        
        # Constantes de tiempo
        self.tau_fast = 0.125
        self.tau_slow = 1.0
        self.alpha_fast = 0.0 # Se calculará con fs real
        self.alpha_slow = 0.0

        # Estado del audio: si no hay entrada disponible la aplicación sigue
        # funcionando para que el usuario pueda abrir la configuración.
        self.stream = None
        self.audio_disponible = False
        self.audio_error = None

        try:
            self.pyaudio_instance = pyaudio.PyAudio()
            
            # Verificar si el dispositivo existe y está disponible
            device_info = None
            if self.device_index is not None:
                try:
                    device_info = self.pyaudio_instance.get_device_info_by_index(self.device_index)
                except Exception:
                    raise ValueError(f"Dispositivo con índice {self.device_index} no encontrado")
                
                if device_info['maxInputChannels'] <= 0:
                    raise ValueError(f"El dispositivo {device_info['name']} no soporta entrada de audio")

            self.stream = self.pyaudio_instance.open(
                format=self.format,
                channels=self.channels,
                rate=self.rate,
                input=True,
                input_device_index=self.device_index,
                frames_per_buffer=self.chunk,
                stream_callback=None
            )

            # Verificar si el stream está activo
            if not self.stream.is_active():
                raise ValueError("No se pudo activar el stream de audio")

            self.audio_disponible = True

        except Exception as e:
            # No se aborta la aplicación: se conserva la instancia de PyAudio
            # para poder reintentar desde la ventana de configuración.
            self.stream = None
            self.audio_disponible = False
            self.audio_error = str(e)
            print(f"AVISO: No se pudo inicializar el dispositivo de audio: {e}")
            print("   Abra 'Configuración de dispositivos' para seleccionar una entrada válida.")
        # ------------------Codigo Yamili-------------------
    
    def initialize_audio_stream(self, device_index=None, rate=None, chunk=None):
        """Inicializa o reinicializa el stream de audio con los parámetros especificados"""
        import time
        
        try:
            # Cerrar stream existente si hay uno
            if getattr(self, 'stream', None) is not None:
                try:
                    if self.stream.is_active():
                        self.stream.stop_stream()
                    self.stream.close()
                    # Importante: dar tiempo al sistema para liberar el dispositivo
                    time.sleep(0.2)
                except Exception as e:
                    print(f"Advertencia al cerrar stream anterior: {e}")
                finally:
                    self.stream = None

            # Crear la instancia de PyAudio si no existe (por ejemplo, si falló
            # la inicialización al arrancar la aplicación)
            if getattr(self, 'pyaudio_instance', None) is None:
                self.pyaudio_instance = pyaudio.PyAudio()
            
            # Actualizar parámetros si se proporcionan
            if rate is not None:
                self.rate = rate
            if chunk is not None:
                self.chunk = chunk
            if device_index is not None:
                self.device_index = device_index  # Actualizar el device_index del modelo
            
            # Verificar si el dispositivo existe y está disponible
            device_info = None
            if device_index is not None:
                try:
                    device_info = self.pyaudio_instance.get_device_info_by_index(device_index)
                except Exception:
                    raise ValueError(f"Dispositivo con índice {device_index} no encontrado")
                
                if device_info['maxInputChannels'] <= 0:
                    raise ValueError(f"El dispositivo {device_info['name']} no soporta entrada de audio")
                
                # Si se proporciona rate, verificar que sea compatible
                if rate is not None:
                    try:
                        # Verificar si el rate es soportado por el dispositivo
                        is_supported = self.pyaudio_instance.is_format_supported(
                            rate,
                            input_device=device_index,
                            input_channels=self.channels,
                            input_format=self.format
                        )
                    except:
                        # Si no es soportado, usar el rate por defecto del device
                        default_rate = int(device_info['defaultSampleRate'])
                        print(f"⚠️ Rate {rate} no soportado, usando rate por defecto {default_rate}")
                        self.rate = default_rate

            self.stream = self.pyaudio_instance.open(
                format=self.format,
                channels=self.channels,
                rate=self.rate,
                input=True,
                input_device_index=device_index,
                frames_per_buffer=self.chunk,
                stream_callback=None
            )

            # Verificar si el stream está activo
            if not self.stream.is_active():
                raise ValueError("No se pudo activar el stream de audio")

            self.audio_disponible = True
            self.audio_error = None
            
            # Reinicializar buffers y datos cuando se cambia el dispositivo
            self.buffer = []
            self.normalized_all = []
            self.times = []
            self.start_time = None
                
        except Exception as e:
            self.stream = None
            self.audio_disponible = False
            self.audio_error = str(e)
            raise Exception(f"Error al inicializar el stream de audio: {str(e)}")
    
# Setters
    def setChunk(self, chunk):
        self.chunk = chunk
    def setFs(self,Fs):
        self.Fs = Fs
    def setSignalData(self, signaldata):
        #print("\n=== setSignalData llamado ===")
        #print(f"Tipo de signaldata: {type(signaldata)}")
        #print(f"Tamaño de signaldata: {len(signaldata) if hasattr(signaldata, '__len__') else 'No tiene longitud'}")
        
        try:
            signaldataA = filtA(signaldata, self.Fs)
            signaldataC = filtC(signaldata, self.Fs)
            self.signaldataZ = signaldata   
            self.signaldataA = signaldataA
            self.signaldataC = signaldataC
            
            #print("Filtros aplicados correctamente")
            #print(f"Tamaños - A: {len(signaldataA)}, C: {len(signaldataC)}, Z: {len(signaldata)}")
            
            # Forma de onda en frecuencia
            #print("\nCalculando FFT...")
            yf = fft(signaldata)
            #print(f"Tamaño de yf: {len(yf)}")
            yf = np.abs(yf[0:int(self.chunk/2)])
            #print(f"Tamaño de yf después de recorte: {len(yf)}")
            
            #print("\nLlamando a setSignalFrec...")
            self.setSignalFrec(yf)  # Guardo en modelo
            #print("setSignalFrec llamado exitosamente")
            
        except Exception as e:
            #print(f"Error en setSignalData: {str(e)}")
            import traceback
            traceback.print_exc()
            
    def setNivelesZ(self, recorderPicoZ=0, recorderInstZ=0, recorderFastZ=0, recorderSlowZ=0, mode='a'):
        if mode == 'a': # voy concatenando los vectores
            self.recorderPicoZ = np.append(self.recorderPicoZ, self.aplicar_calibracion_spl(recorderPicoZ))
            
            # Inst
            new_inst_val = self.aplicar_calibracion_spl(recorderInstZ)
            self.recorderInstZ = np.append(self.recorderInstZ, new_inst_val)
            new_inst_min = np.min(self.recorderInstZ)
            new_inst_max = np.max(self.recorderInstZ)
            self.recorderInstZ_min = np.append(self.recorderInstZ_min, new_inst_min)
            self.recorderInstZ_max = np.append(self.recorderInstZ_max, new_inst_max)

            # Fast
            new_fast_val = self.aplicar_calibracion_spl(recorderFastZ)
            self.recorderFastZ = np.append(self.recorderFastZ, new_fast_val)
            new_fast_min = np.min(self.recorderFastZ)
            new_fast_max = np.max(self.recorderFastZ)
            self.recorderFastZ_min = np.append(self.recorderFastZ_min, new_fast_min)
            self.recorderFastZ_max = np.append(self.recorderFastZ_max, new_fast_max)

            # Slow
            new_slow_val = self.aplicar_calibracion_spl(recorderSlowZ)
            self.recorderSlowZ = np.append(self.recorderSlowZ, new_slow_val)
            new_slow_min = np.min(self.recorderSlowZ)
            new_slow_max = np.max(self.recorderSlowZ)
            self.recorderSlowZ_min = np.append(self.recorderSlowZ_min, new_slow_min)
            self.recorderSlowZ_max = np.append(self.recorderSlowZ_max, new_slow_max)

        if mode == 'r': # reseteo los vectores a 0
            self.recorderPicoZ = np.empty(0)
            self.recorderInstZ = np.empty(0)
            self.recorderFastZ = np.empty(0)
            self.recorderSlowZ = np.empty(0)
            self.recorderInstZ_min = np.empty(0)
            self.recorderInstZ_max = np.empty(0)
            self.recorderFastZ_min = np.empty(0)
            self.recorderFastZ_max = np.empty(0)
            self.recorderSlowZ_min = np.empty(0)
            self.recorderSlowZ_max = np.empty(0)
    def setNivelesC(self, recorderPicoC=0, recorderInstC=0, recorderFastC=0, recorderSlowC=0, mode='a'):
        if mode == 'a':
            self.recorderPicoC = np.append(self.recorderPicoC, self.aplicar_calibracion_spl(recorderPicoC))
            
            # Inst
            new_inst_val = self.aplicar_calibracion_spl(recorderInstC)
            self.recorderInstC = np.append(self.recorderInstC, new_inst_val)
            new_inst_min = np.min(self.recorderInstC)
            new_inst_max = np.max(self.recorderInstC)
            self.recorderInstC_min = np.append(self.recorderInstC_min, new_inst_min)
            self.recorderInstC_max = np.append(self.recorderInstC_max, new_inst_max)

            # Fast
            new_fast_val = self.aplicar_calibracion_spl(recorderFastC)
            self.recorderFastC = np.append(self.recorderFastC, new_fast_val)
            new_fast_min = np.min(self.recorderFastC)
            new_fast_max = np.max(self.recorderFastC)
            self.recorderFastC_min = np.append(self.recorderFastC_min, new_fast_min)
            self.recorderFastC_max = np.append(self.recorderFastC_max, new_fast_max)

            # Slow
            new_slow_val = self.aplicar_calibracion_spl(recorderSlowC)
            self.recorderSlowC = np.append(self.recorderSlowC, new_slow_val)
            new_slow_min = np.min(self.recorderSlowC)
            new_slow_max = np.max(self.recorderSlowC)
            self.recorderSlowC_min = np.append(self.recorderSlowC_min, new_slow_min)
            self.recorderSlowC_max = np.append(self.recorderSlowC_max, new_slow_max)

        if mode == 'r':
            self.recorderPicoC = np.empty(0)
            self.recorderInstC = np.empty(0)
            self.recorderFastC = np.empty(0)
            self.recorderSlowC = np.empty(0)
            self.recorderInstC_min = np.empty(0)
            self.recorderInstC_max = np.empty(0)
            self.recorderFastC_min = np.empty(0)
            self.recorderFastC_max = np.empty(0)
            self.recorderSlowC_min = np.empty(0)
            self.recorderSlowC_max = np.empty(0)
    def setNivelesA(self, recorderPicoA = 0, recorderInstA = 0, recorderFastA = 0, recorderSlowA = 0, mode='a'):
        if mode == 'a':
            self.recorderPicoA = np.append(self.recorderPicoA, self.aplicar_calibracion_spl(recorderPicoA))

            # Inst
            new_inst_val = self.aplicar_calibracion_spl(recorderInstA)
            self.recorderInstA = np.append(self.recorderInstA, new_inst_val)
            new_inst_min = np.min(self.recorderInstA)
            new_inst_max = np.max(self.recorderInstA)
            self.recorderInstA_min = np.append(self.recorderInstA_min, new_inst_min)
            self.recorderInstA_max = np.append(self.recorderInstA_max, new_inst_max)

            # Fast
            new_fast_val = self.aplicar_calibracion_spl(recorderFastA)
            self.recorderFastA = np.append(self.recorderFastA, new_fast_val)
            new_fast_min = np.min(self.recorderFastA)
            new_fast_max = np.max(self.recorderFastA)
            self.recorderFastA_min = np.append(self.recorderFastA_min, new_fast_min)
            self.recorderFastA_max = np.append(self.recorderFastA_max, new_fast_max)

            # Slow
            new_slow_val = self.aplicar_calibracion_spl(recorderSlowA)
            self.recorderSlowA = np.append(self.recorderSlowA, new_slow_val)
            new_slow_min = np.min(self.recorderSlowA)
            new_slow_max = np.max(self.recorderSlowA)
            self.recorderSlowA_min = np.append(self.recorderSlowA_min, new_slow_min)
            self.recorderSlowA_max = np.append(self.recorderSlowA_max, new_slow_max)

        if mode == 'r':
            self.recorderPicoA = np.empty(0)
            self.recorderInstA = np.empty(0)
            self.recorderFastA = np.empty(0)
            self.recorderSlowA = np.empty(0)
            self.recorderInstA_min = np.empty(0)
            self.recorderInstA_max = np.empty(0)
            self.recorderFastA_min = np.empty(0)
            self.recorderFastA_max = np.empty(0)
            self.recorderSlowA_min = np.empty(0)
            self.recorderSlowA_max = np.empty(0)    
    def setSignalFrec(self, SignalFrec):
        #print("\n=== setSignalFrec llamado ===")
        #print(f"Tipo de SignalFrec: {type(SignalFrec)}")
        #print(f"Tamaño de SignalFrec: {len(SignalFrec) if hasattr(SignalFrec, '__len__') else 'No tiene longitud'}")
        
        try:
            SignalFrecC = filtFrecC(SignalFrec, self.Fs)
            SignalFrecA = filtFrecA(SignalFrec, self.Fs)
            self.SignalFrecA = SignalFrecA
            self.SignalFrecC = SignalFrecC
            self.SignalFrecZ = SignalFrec
            
            # Debug: Verificar tamaños
            #print(f"Tamaños - A: {len(SignalFrecA)}, C: {len(SignalFrecC)}, Z: {len(SignalFrec)}")
            
            # Verificar algunos valores
            #if len(SignalFrec) > 100:
                #print(f"Valor en 1kHz (Z): {SignalFrec[100]}")
                #print(f"Valor en 1kHz (A): {SignalFrecA[100]}")
                #print(f"Valor en 1kHz (C): {SignalFrecC[100]}")
        except Exception as e:
            print(f"Error en setSignalFrec: {str(e)}")
    def setCalibracionAutomatica(self, k):
        self.offset_calibracion_spl = k

    def set_ruta_archivo_calibracion(self, ruta):
        self.ruta_archivo_calibracion = ruta

    def get_ruta_archivo_calibracion(self):
        return self.ruta_archivo_calibracion

    def set_calibracion_offset_spl(self, offset):
        self.offset_calibracion_spl = offset

    def get_calibracion_offset_spl(self):
        return self.offset_calibracion_spl

    def aplicar_calibracion_spl(self, valor_dbfs):
        if hasattr(self, 'calibracion_activa') and self.calibracion_activa:
            return valor_dbfs + self.offset_calibracion_spl
        return valor_dbfs

    def getDispositivosEntradaRate(self):
        return self.dispEnRate
    
# Getters
    def getFs(self):
        return self.Fs    
    def getSignalData(self, Mode='Z'):
        if Mode == 'Z':
            return self.signaldataZ
        if Mode == 'C':
            return self.signaldataC
        if Mode == 'A':
            return self.signaldataA
    def getSignalFrec(self, Mode='Z'):
        #print(f"\n=== Llamada a getSignalFrec con Mode={Mode} ===")
        
        # Obtener el espectro según el modo
        if Mode == 'Z':
            mag_spec = self.SignalFrecZ
        elif Mode == 'C':
            mag_spec = self.SignalFrecC
        elif Mode == 'A':
            mag_spec = self.SignalFrecA
        else:
            mag_spec = np.array([])
        
        # Debug detallado
        #print(f"Tipo de mag_spec: {type(mag_spec)}")
        #print(f"Tamaño de mag_spec: {len(mag_spec) if hasattr(mag_spec, '__len__') else 'No tiene longitud'}")
        
        if len(mag_spec) > 0:
            try:
                #print(f"\nFiltro {Mode} - Valores de muestra:")
                #print(f"Longitud total: {len(mag_spec)}")
                #print(f"Primeros 5 valores: {mag_spec[:5]}")
                
                # Verificar índices antes de acceder
                idx_100hz = min(10, len(mag_spec)-1)
                idx_1khz = min(100, len(mag_spec)-1)
                idx_10khz = min(1000, len(mag_spec)-1)
                
                #print(f"100Hz (idx {idx_100hz}): {mag_spec[idx_100hz]:.2f}")
                #print(f"1kHz (idx {idx_1khz}): {mag_spec[idx_1khz]:.2f}")
                #print(f"10kHz (idx {idx_10khz}): {mag_spec[idx_10khz]:.2f}")
            except Exception as e:
                print(f"Error al imprimir valores de muestra: {str(e)}")
        else:
            print("mag_spec está vacío o no tiene datos")
        
        return mag_spec
    def getDispositivosEntrada(self, mode):
        if mode == 'indice':
            return self.dispEnIndice
        if mode == 'nombre':
            return self.dispEn
    def getDispositivosSalida(self, mode):
        if mode == 'indice':
            return self.dispSalIndice
        if mode == 'nombre':
            return self.dispSal
    
    def getDispositivoActual(self):
        """Retorna el índice del dispositivo de entrada actualmente configurado en el modelo."""
        if hasattr(self, 'device_index'):
            return self.device_index
        return None
    
    def getDispositivoSalidaActual(self):
        """Retorna el índice del dispositivo de salida actualmente en uso"""
        # Usar el device_index_salida almacenado en el modelo
        if hasattr(self, 'device_index_salida'):
            return self.device_index_salida
        return None
    
    def setDispositivoSalida(self, device_index_salida):
        """Establece el dispositivo de salida"""
        self.device_index_salida = device_index_salida
    def getNivelesA(self):
        return {
            'pico': self.recorderPicoA,
            'inst': self.recorderInstA, 'inst_min': self.recorderInstA_min, 'inst_max': self.recorderInstA_max,
            'fast': self.recorderFastA, 'fast_min': self.recorderFastA_min, 'fast_max': self.recorderFastA_max,
            'slow': self.recorderSlowA, 'slow_min': self.recorderSlowA_min, 'slow_max': self.recorderSlowA_max,
            'leq': self.recorderLeqA,
            'l01': self.recorderL01A,
            'l10': self.recorderL10A,
            'l50': self.recorderL50A,
            'l90': self.recorderL90A,
            'l99': self.recorderL99A
        }
            
    def getNivelesC(self):
        return {
            'pico': self.recorderPicoC,
            'inst': self.recorderInstC, 'inst_min': self.recorderInstC_min, 'inst_max': self.recorderInstC_max,
            'fast': self.recorderFastC, 'fast_min': self.recorderFastC_min, 'fast_max': self.recorderFastC_max,
            'slow': self.recorderSlowC, 'slow_min': self.recorderSlowC_min, 'slow_max': self.recorderSlowC_max,
            'leq': self.recorderLeqC,
            'l01': self.recorderL01C,
            'l10': self.recorderL10C,
            'l50': self.recorderL50C,
            'l90': self.recorderL90C,
            'l99': self.recorderL99C
        }

    def getNivelesZ(self):
        return {
            'pico': self.recorderPicoZ,
            'inst': self.recorderInstZ, 'inst_min': self.recorderInstZ_min, 'inst_max': self.recorderInstZ_max,
            'fast': self.recorderFastZ, 'fast_min': self.recorderFastZ_min, 'fast_max': self.recorderFastZ_max,
            'slow': self.recorderSlowZ, 'slow_min': self.recorderSlowZ_min, 'slow_max': self.recorderSlowZ_max,
            'leq': self.recorderLeqZ,
            'l01': self.recorderL01Z,
            'l10': self.recorderL10Z,
            'l50': self.recorderL50Z,
            'l90': self.recorderL90Z,
            'l99': self.recorderL99Z
        }
    def activar_calibracion(self, activar=True):
        self.calibracion_activa = activar
        
    # ====== Niveles Equivalentes (Leq) y Percentiles ======
    def calculate_leq_and_percentiles(self):
        """
        Calcula los niveles equivalentes (Leq) y percentiles estadísticos
        para los filtros A, C y Z usando los valores Fast.
        
        Returns:
            dict: Diccionario con los resultados para cada filtro (A, C, Z)
        """
        results = {}
        sel_datos = -1000 # cantidad de datos para utilizar en el calculo de los percentiles
        # Para cada tipo de filtro (A, C, Z)
        for filtro in ['A', 'C', 'Z']:
            # Obtener los datos Fast del filtro correspondiente
            fast_data = getattr(self, f'recorderFast{filtro}')
            
            # Si no hay datos, establecer valores por defecto
            if len(fast_data) == 0:
                results[f'Leq{filtro}'] = 0.0
                results[f'L01{filtro}'] = 0.0
                results[f'L10{filtro}'] = 0.0
                results[f'L50{filtro}'] = 0.0
                results[f'L90{filtro}'] = 0.0
                results[f'L99{filtro}'] = 0.0
                continue
                
            # Calcular Leq (RMS de los valores Fast)
            leq = self._calculate_leq(fast_data)
            
            # Calcular percentiles
            if len(fast_data) < 1000:
                percentiles = self._calculate_percentiles(fast_data)
            else:
                percentiles = self._calculate_percentiles(fast_data[sel_datos:])

            # Los datos ya están calibrados, no se aplica de nuevo
            leq_calibrado = leq
            percentiles_calibrados = percentiles
            
            # Guardar resultados
            results[f'Leq{filtro}'] = leq_calibrado
            for p_name, p_value in percentiles_calibrados.items():
                results[f'L{p_name}{filtro}'] = p_value
            
            # Guardar en atributos de la clase
            setattr(self, f'Leq{filtro}', leq_calibrado)
            for p_name, p_value in percentiles_calibrados.items():
                setattr(self, f'L{p_name}{filtro}', p_value)
        
        return results
    
    def _calculate_leq(self, data):
        """
        Calcula el nivel equivalente (Leq) como el RMS de los datos.
        
        Args:
            data (numpy.ndarray): Vector con los niveles de presión sonora.
            
        Returns:
            float: Nivel equivalente en dB.
        """
        if len(data) == 0:
            return 0.0
            
        # Convertir de dB a presión cuadrática
        p_squared = 10 ** (data / 10)
        
        # Calcular media cuadrática
        mean_p_squared = np.mean(p_squared)
        
        # Convertir de vuelta a dB
        leq = 10 * np.log10(mean_p_squared) if mean_p_squared > 0 else -np.inf
        
        return leq if np.isfinite(leq) else 0.0
    
    def _calculate_percentiles(self, data):
        """
        Calcula los percentiles estadísticos L01, L10, L50, L90, L99.
        
        Args:
            data (numpy.ndarray): Vector con los niveles de presión sonora.
            
        Returns:
            dict: Diccionario con los percentiles calculados.
        """
        if len(data) == 0:
            return {'01': 0.0, '10': 0.0, '50': 0.0, '90': 0.0, '99': 0.0}
            
        # Calcular percentiles usando numpy
        percentiles = {
            '01': float(np.percentile(data, 1)),
            '10': float(np.percentile(data, 10)),
            '50': float(np.percentile(data, 50)),  # Mediana
            '90': float(np.percentile(data, 90)),
            '99': float(np.percentile(data, 99))
        }
        
        return percentiles
    
    def update_statistical_levels_history(self, stats):
        """
        Actualiza los arrays históricos de niveles estadísticos con los nuevos valores calculados.
        
        Args:
            stats (dict): Diccionario con los niveles estadísticos calculados
        """
        # Función auxiliar para agregar valor a un array con límite de tamaño
        def append_with_limit(array, value, max_size=1000):
            new_array = np.append(array, value)
            #if len(new_array) > max_size:
            #    new_array = new_array[-max_size:]  # Mantener solo los últimos max_size valores
            return new_array
        
        # Actualizar arrays del filtro Z
        if 'LeqZ' in stats:
            self.recorderLeqZ = append_with_limit(self.recorderLeqZ, stats['LeqZ'])
        if 'L01Z' in stats:
            self.recorderL01Z = append_with_limit(self.recorderL01Z, stats['L01Z'])
        if 'L10Z' in stats:
            self.recorderL10Z = append_with_limit(self.recorderL10Z, stats['L10Z'])
        if 'L50Z' in stats:
            self.recorderL50Z = append_with_limit(self.recorderL50Z, stats['L50Z'])
        if 'L90Z' in stats:
            self.recorderL90Z = append_with_limit(self.recorderL90Z, stats['L90Z'])
        if 'L99Z' in stats:
            self.recorderL99Z = append_with_limit(self.recorderL99Z, stats['L99Z'])
        
        # Actualizar arrays del filtro C
        if 'LeqC' in stats:
            self.recorderLeqC = append_with_limit(self.recorderLeqC, stats['LeqC'])
        if 'L01C' in stats:
            self.recorderL01C = append_with_limit(self.recorderL01C, stats['L01C'])
        if 'L10C' in stats:
            self.recorderL10C = append_with_limit(self.recorderL10C, stats['L10C'])
        if 'L50C' in stats:
            self.recorderL50C = append_with_limit(self.recorderL50C, stats['L50C'])
        if 'L90C' in stats:
            self.recorderL90C = append_with_limit(self.recorderL90C, stats['L90C'])
        if 'L99C' in stats:
            self.recorderL99C = append_with_limit(self.recorderL99C, stats['L99C'])
        
        # Actualizar arrays del filtro A
        if 'LeqA' in stats:
            self.recorderLeqA = append_with_limit(self.recorderLeqA, stats['LeqA'])
        if 'L01A' in stats:
            self.recorderL01A = append_with_limit(self.recorderL01A, stats['L01A'])
        if 'L10A' in stats:
            self.recorderL10A = append_with_limit(self.recorderL10A, stats['L10A'])
        if 'L50A' in stats:
            self.recorderL50A = append_with_limit(self.recorderL50A, stats['L50A'])
        if 'L90A' in stats:
            self.recorderL90A = append_with_limit(self.recorderL90A, stats['L90A'])
        if 'L99A' in stats:
            self.recorderL99A = append_with_limit(self.recorderL99A, stats['L99A'])
    
# -------------- funcion codigo YAMILI-----------------
    def normalize_data(self, data):
        """Normaliza los datos a un rango de -1 a 1"""
        return data / self.max_int16

    # def calculate_db(self, data):
    #     """Calcula el nivel en decibelios"""
    #     normalized = self.normalize_data(data)
    #     rms = np.sqrt(np.mean(normalized**2))
    #     if rms < 1e-10:  # Evitar log(0)
    #         return -100.0
    #     db = 20 * np.log10(rms / self.reference)
    #     return max(-100.0, min(db, 0.0))  # Limitar entre -100 y 0 dB

    def calculate_fft(self, data, rate=None, n_samples=None):
        """Calcula la FFT de los datos de audio y devuelve la magnitud en dBFS
        
        Args:
            data: Datos de audio a procesar
            rate: Frecuencia de muestreo (Hz). Si es None, usa self.rate
            n_samples: Número de muestras a usar para FFT. Si es None, usa len(data)
                      Si n_samples > len(data), se aplica zero-padding
                      Si n_samples < len(data), se truncan los datos
        """
        if len(data) == 0:
            return [], []
        
        # Usar frecuencia de muestreo proporcionada o la del modelo
        if rate is None:
            rate = self.rate
        
        # Usar número de muestras proporcionado o la longitud de los datos
        if n_samples is None:
            n_samples = len(data)
        
        # Ajustar los datos según n_samples
        if n_samples > len(data):
            # Zero-padding: agregar ceros al final
            data_adjusted = np.pad(data, (0, n_samples - len(data)), mode='constant')
        elif n_samples < len(data):
            # Truncar: tomar solo las primeras n_samples muestras
            data_adjusted = data[:n_samples]
        else:
            data_adjusted = data
        
        # Aplicar ventana de Hann para reducir el leakage espectral
        window = np.hanning(len(data_adjusted))
        window_gain = np.mean(window**2)  # Factor de corrección de la ventana
        
        # Calcular FFT
        fft_data = np.fft.rfft(data_adjusted * window)
        N = len(data_adjusted)
        
        # Calcular magnitud y escalar correctamente
        fft_magnitude = np.abs(fft_data) / (N * np.sqrt(window_gain))
        
        # Convertir a dBFS (decibeles relativos a full scale)
        fft_magnitude_db = 20 * np.log10(np.maximum(fft_magnitude / self.max_int16, 1e-10))
        
        # Obtener frecuencias correspondientes usando la frecuencia de muestreo especificada
        fft_freqs = np.fft.rfftfreq(N, d=1.0/rate)
        
        # Filtrar frecuencias positivas
        valid = fft_freqs > 0
        
        # Aplicar calibración
        calibrated_fft_db = self.aplicar_calibracion_spl(fft_magnitude_db[valid])
        
        return fft_freqs[valid], calibrated_fft_db

    def calcular_tercios_octava(self, fft_freqs, fft_magnitude_db):
        """
        Calcula los niveles en bandas de tercio de octava a partir de la FFT en tiempo real.
        Usa valores en dB y toma el promedio energético (RMS) de los valores en cada banda.
        Devuelve:   bandas: frecuencias centrales de cada banda
                    niveles: nivel promedio en dB de cada banda
        """
        # Frecuencias centrales típicas de tercios de octava (20 Hz a 20 kHz)
        fcs = [16, 20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000]
        bandas = []
        niveles = []
        
        for i, fc in enumerate(fcs):
            # Definir el rango de frecuencias para esta banda
            if i == 0:
                f_low = 0
                f_high = (16 + 20) / 2
            elif i == len(fcs) - 1:
                f_low = (16000 + 20000) / 2
                f_high = fft_freqs[-1] if len(fft_freqs) > 0 else 20000
            else:
                f_low = (fcs[i-1] + fc) / 2
                f_high = (fc + fcs[i+1]) / 2
                
            # Encontrar los índices de frecuencias que están en este rango
            indices = np.where((fft_freqs >= f_low) & (fft_freqs < f_high))[0]
            
            if len(indices) > 0:
                # Convertir de dB a magnitud, promediar y volver a dB (promedio energético)
                magnitudes = 10 ** (fft_magnitude_db[indices] / 20)  # dB a magnitud
                rms = np.sqrt(np.mean(magnitudes ** 2))  # RMS en magnitud
                nivel_db = 20 * np.log10(max(rms, 1e-6))  # De vuelta a dB con piso de -120 dB
                bandas.append(fc)
                niveles.append(nivel_db)
            else:
                # Si no hay datos en esta banda, asignar -120 dB
                bandas.append(fc)
                niveles.append(-120.0)
                
        self.modo_espectro = "tercio"
        self.ultimas_bandas = np.array(bandas)
        self.ultimos_niveles = np.array(niveles)
        return self.ultimas_bandas, self.ultimos_niveles

    def calcular_octavas(self, fft_freqs, fft_magnitude_db):
        """
        Calcula los niveles en bandas de octava a partir de la FFT.
        Usa valores en dB y toma el promedio energético (RMS) de los valores en cada banda.
        
        Devuelve:
            bandas: frecuencias centrales de cada banda
            niveles: nivel promedio en dB de cada banda
        """
        # Frecuencias centrales típicas de bandas de octava (20 Hz a 20 kHz)
        fcs = [31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
        
        bandas = []
        niveles = []
        
        for i, fc in enumerate(fcs):
            # En bandas de octava, el ancho se define como fc / √2 a fc * √2
            f_low = fc / np.sqrt(2)
            f_high = fc * np.sqrt(2)
            
            # Buscar los índices dentro de ese rango
            indices = np.where((fft_freqs >= f_low) & (fft_freqs < f_high))[0]
            
            if len(indices) > 0:
                # Convertir de dB a magnitud, promediar y volver a dB (promedio energético)
                magnitudes = 10 ** (fft_magnitude_db[indices] / 20)  # dB a magnitud
                rms = np.sqrt(np.mean(magnitudes ** 2))  # RMS en magnitud
                nivel_db = 20 * np.log10(max(rms, 1e-6))  # De vuelta a dB con piso de -120 dB
                bandas.append(fc)
                niveles.append(nivel_db)
            else:
                # Si no hay datos en esta banda, asignar -120 dB
                bandas.append(fc)
                niveles.append(-120.0)
        
        self.modo_espectro = "octava"
        self.ultimas_bandas = np.array(bandas)
        self.ultimos_niveles = np.array(niveles)
        return self.ultimas_bandas, self.ultimos_niveles

    def get_bandas_y_niveles(self):
        return self.ultimas_bandas, self.ultimos_niveles

    # --- Fuente de audio: archivo importado ---
    def cargar_archivo(self, data_int16):
        """Guarda la señal importada (int16, mono, a self.rate) para reproducirla."""
        self.archivo_data = np.asarray(data_int16, dtype=np.int16)
        self.archivo_pos = 0

    def iniciar_reproduccion_archivo(self):
        """Activa el archivo importado como fuente de get_audio_data()."""
        self.buffer = []
        self.normalized_all = []
        self.times = []
        self.start_time = None
        self.archivo_pos = 0
        self.archivo_t0 = time.time()
        self.fuente_archivo = True

    def detener_reproduccion_archivo(self):
        self.fuente_archivo = False
        self.archivo_t0 = None

    def reset_historial_espectral(self, maxlen=1000):
        """Vacía el historial de bandas (octavas/tercios) usado por las barras estadísticas.
        maxlen=None conserva todo el historial (análisis completo de un archivo)."""
        self.history_octaves_Z = deque(maxlen=maxlen)
        self.history_thirds_Z = deque(maxlen=maxlen)
        self.current_fast_oct_Z = None
        self.current_slow_oct_Z = None
        self.current_peak_oct_Z = None
        self.current_fast_ter_Z = None
        self.current_slow_ter_Z = None
        self.current_peak_ter_Z = None

    def archivo_finalizado(self):
        return self.archivo_pos >= len(self.archivo_data)

    def chunks_pendientes_archivo(self, maximo=50):
        """Cantidad de bloques completos (de self.chunk muestras) que ya sonaron y
        todavía no se procesaron. None si el archivo terminó; 0 si hay que esperar."""
        restantes = (len(self.archivo_data) - self.archivo_pos) // self.chunk
        if restantes <= 0:
            return None
        objetivo = int((time.time() - self.archivo_t0) * self.rate)
        n = (objetivo - self.archivo_pos) // self.chunk
        return int(min(max(n, 0), restantes, maximo))

    def _leer_chunk_archivo(self):
        """Devuelve el siguiente bloque de tamaño fijo (self.chunk), igual que el micrófono
        y que el análisis del archivo completo. None si no queda un bloque completo."""
        fin = self.archivo_pos + self.chunk
        if fin > len(self.archivo_data):
            self.archivo_pos = len(self.archivo_data)
            return None
        data = self.archivo_data[self.archivo_pos:fin]
        self.archivo_pos = fin
        return data

    def get_audio_data(self):
        if self.fuente_archivo:
            return self._get_audio_data_archivo()
        try:
            # Sin dispositivo de entrada no hay nada que leer
            if getattr(self, 'stream', None) is None:
                raise Exception("Dispositivo de entrada de audio no disponible")

            # Verificar si el stream está activo
            if not self.stream.is_active():
                raise Exception("Stream de audio no activo")

            # Iniciar start_time si no está establecido
            if self.start_time is None:
                self.start_time = time.time()
                self.normalized_all = []  # Volver a inicializar normalized_all cuando se inicia un nuevo stream
                self.times = []  # Resetear el tiempo cuando se inicia un nuevo stream
            # Leer nuevo chunk de audio
            data = self.stream.read(self.chunk, exception_on_overflow=False)
            if not data:
                raise Exception("No se recibieron datos del dispositivo")

            # Luego de cada lectura de audio se calcula la diferencia de tiempo
            current_time = time.time()
            time_diff = current_time - self.start_time
            self.times.append(time_diff)

            # Comparar current_data con data, para verificar que no se vea afectada la amplitud de onda
            current_data = np.frombuffer(data, dtype=np.int16)
            #print("current_data max:", np.max(current_data), "min:", np.min(current_data))
            # Verificar que la conversión mantiene la amplitud de la onda
            # Convertir data (bytes) a int16 para comparar amplitudes
            data_as_int16 = np.frombuffer(data, dtype=np.int16)
            
            # Comparar las amplitudes máximas y mínimas de la onda
            #if (np.max(current_data) != np.max(data_as_int16) or 
            #    np.min(current_data) != np.min(data_as_int16) or
            #    np.mean(np.abs(current_data)) != np.mean(np.abs(data_as_int16))):
                #print(f"Advertencia: Posible pérdida de amplitud en la conversión")
                #print(f"Data max: {np.max(data_as_int16)}, Current max: {np.max(current_data)}")
                #print(f"Data min: {np.min(data_as_int16)}, Current min: {np.min(current_data)}")
                #print(f"Data mean abs: {np.mean(np.abs(data_as_int16)):.2f}, Current mean abs: {np.mean(np.abs(current_data)):.2f}")
            
            # Verificar que los valores están dentro del rango esperado para int16
            if np.any(current_data < -32768) or np.any(current_data > 32767):
                raise Exception("Error en la conversión de datos: valores fuera de rango")
            
            # Verificar si los datos son válidos
            if len(current_data) == 0 or np.all(current_data == 0):
                raise Exception("Datos de audio inválidos o silenciosos")
            
            # Agregar el nuevo chunk al buffer
            self.buffer.append(current_data)
            
            # Mantener solo los últimos max_chunks
            if len(self.buffer) > self.max_chunks:
                self.buffer.pop(0)  # Eliminar el chunk más antiguo
                self.times.pop(0)  # Remove corresponding time
                self.normalized_all.pop(0)
            
            # Concatenar todos los chunks en un solo array
            all_data = np.concatenate(self.buffer)
            
            # Calcular valores normalizados y dB
            normalized_current = self.normalize_data(current_data)
            self.normalized_all.append(normalized_current)
            # current_db = self.calculate_db(current_data)
            
            # Convertir normalized_all a array numpy para mejor rendimiento
            normalized_all_array = np.concatenate(self.normalized_all)
            
            # Calcular FFT para el espectro de frecuencia
            fft_freqs, fft_db = self.calculate_fft(current_data)

            # Actualizar historial espectral para estadísticas
            self._update_z_history(fft_freqs, fft_db)

            #print("Normalized_current: ", normalized_current)
            
            # return current_data, all_data, normalized_current, normalized_all_array, current_db, self.times, fft_freqs, fft_db
            return current_data, all_data, normalized_current, normalized_all_array, self.times, fft_freqs, fft_db

        except Exception as e:
            #print(f"Error en get_audio_data: {e}")
            empty_current = np.zeros(self.chunk)
            empty_all = np.zeros(self.chunk * len(self.buffer) if self.buffer else self.chunk)
            return empty_current, empty_all, empty_current, empty_all, self.times, [], []

    def _get_audio_data_archivo(self):
        """Equivalente a get_audio_data() pero leyendo del archivo importado.
        Devuelve None cuando se llegó al final del archivo."""
        if self.start_time is None:
            self.start_time = time.time()
            self.normalized_all = []
            self.times = []

        pos_inicio = self.archivo_pos
        current_data = self._leer_chunk_archivo()
        if current_data is None or len(current_data) == 0:
            return None

        # Tiempo del archivo (no del reloj) para el eje X
        self.times.append(pos_inicio / self.rate)

        self.buffer.append(current_data)
        if len(self.buffer) > self.max_chunks:
            self.buffer.pop(0)
            self.times.pop(0)
            self.normalized_all.pop(0)

        all_data = np.concatenate(self.buffer)
        normalized_current = self.normalize_data(current_data)
        self.normalized_all.append(normalized_current)
        normalized_all_array = np.concatenate(self.normalized_all)

        fft_freqs, fft_db = self.calculate_fft(current_data)
        self._update_z_history(fft_freqs, fft_db)

        return current_data, all_data, normalized_current, normalized_all_array, self.times, fft_freqs, fft_db

    def _update_z_history(self, fft_freqs, fft_db):
        """Calcula y almacena los niveles de octava y tercio (Z) para historial.
           También actualiza los valores Fast, Slow y Peak."""
        try:
             # Reutilizamos la lógica de cálculo pero sin modificar el estado global del modelo "ultimos_niveles"
            
            # Calcular alphas si no están seteados (depende del chunk rate aprox)
            # dt = chunk / rate. Ej: 1024 / 44100 ~= 0.023s
            if self.alpha_fast == 0.0:
                dt = self.chunk / self.rate
                self.alpha_fast = 1.0 - np.exp(-dt / self.tau_fast)
                self.alpha_slow = 1.0 - np.exp(-dt / self.tau_slow)
            
            # --- Octavas ---
            fcs_oct = [31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
            niveles_oct = []
            power_oct = [] # Para cálculos en energía
            
            for fc in fcs_oct:
                f_low = fc / np.sqrt(2)
                f_high = fc * np.sqrt(2)
                indices = np.where((fft_freqs >= f_low) & (fft_freqs < f_high))[0]
                if len(indices) > 0:
                    magnitudes = 10 ** (fft_db[indices] / 20)
                    mean_sq = np.mean(magnitudes ** 2)
                    rms = np.sqrt(mean_sq)
                    val_db = 20 * np.log10(max(rms, 1e-12))
                    niveles_oct.append(val_db)
                    power_oct.append(mean_sq)
                else:
                    niveles_oct.append(-120.0)
                    power_oct.append(1e-12) # Piso muy bajo
            
            self.history_octaves_Z.append(niveles_oct)
            if self.history_bands_oct is None:
                self.history_bands_oct = np.array(fcs_oct)

            # Actualizar Fast/Slow/Peak Octavas
            current_pow_oct = np.array(power_oct)
            
            # Inicializar si es None
            if self.current_fast_oct_Z is None: self.current_fast_oct_Z = current_pow_oct
            if self.current_slow_oct_Z is None: self.current_slow_oct_Z = current_pow_oct
            if self.current_peak_oct_Z is None: self.current_peak_oct_Z = np.array(niveles_oct) # Peak en dB
            
            # EMA Power
            self.current_fast_oct_Z = self.alpha_fast * current_pow_oct + (1 - self.alpha_fast) * self.current_fast_oct_Z
            self.current_slow_oct_Z = self.alpha_slow * current_pow_oct + (1 - self.alpha_slow) * self.current_slow_oct_Z
            
            # Peak Hold (en dB)
            current_db_oct = np.array(niveles_oct)
            self.current_peak_oct_Z = np.maximum(self.current_peak_oct_Z, current_db_oct)

            # --- Tercios ---
            fcs_ter = [16, 20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000]
            niveles_ter = []
            power_ter = []
            
            for i, fc in enumerate(fcs_ter):
                if i == 0:
                    f_low = 0
                    f_high = (16 + 20) / 2
                elif i == len(fcs_ter) - 1:
                    f_low = (16000 + 20000) / 2
                    f_high = fft_freqs[-1] if len(fft_freqs) > 0 else 20000
                else:
                    f_low = (fcs_ter[i-1] + fc) / 2
                    f_high = (fc + fcs_ter[i+1]) / 2
                    
                indices = np.where((fft_freqs >= f_low) & (fft_freqs < f_high))[0]
                if len(indices) > 0:
                    magnitudes = 10 ** (fft_db[indices] / 20)
                    mean_sq = np.mean(magnitudes ** 2)
                    rms = np.sqrt(mean_sq)
                    val_db = 20 * np.log10(max(rms, 1e-12))
                    niveles_ter.append(val_db)
                    power_ter.append(mean_sq)
                else:
                    niveles_ter.append(-120.0)
                    power_ter.append(1e-12)

            self.history_thirds_Z.append(niveles_ter)
            if self.history_bands_ter is None:
                self.history_bands_ter = np.array(fcs_ter)
                
            # Actualizar Fast/Slow/Peak Tercios
            current_pow_ter = np.array(power_ter)
            
            if self.current_fast_ter_Z is None: self.current_fast_ter_Z = current_pow_ter
            if self.current_slow_ter_Z is None: self.current_slow_ter_Z = current_pow_ter
            if self.current_peak_ter_Z is None: self.current_peak_ter_Z = np.array(niveles_ter) 

            self.current_fast_ter_Z = self.alpha_fast * current_pow_ter + (1 - self.alpha_fast) * self.current_fast_ter_Z
            self.current_slow_ter_Z = self.alpha_slow * current_pow_ter + (1 - self.alpha_slow) * self.current_slow_ter_Z
            
            current_db_ter = np.array(niveles_ter)
            self.current_peak_ter_Z = np.maximum(self.current_peak_ter_Z, current_db_ter)

        except Exception as e:
            print(f"Error updating spectral history: {e}")

    def get_spectral_stats(self, band_type, metric):
        """
        Calcula estadísticas espectrales (Lxx, Leq, Min, Max) para las bandas.
        Retorna (bandas, niveles).
        """
        if band_type == "Barras-octavas":
            history = self.history_octaves_Z
            bandas = self.history_bands_oct
        else:
            history = self.history_thirds_Z
            bandas = self.history_bands_ter
            
        if not history or len(history) == 0:
            return np.array([]), np.array([])
            
        data = np.array(history) # Shape: (chunks, n_bands)
        
        if metric == "Inst":
            return bandas, data[-1]
        elif metric == "Fast":
            # Retornar valor Fast actual (convertir de power a dB)
            pow_data = self.current_fast_oct_Z if band_type == "Barras-octavas" else self.current_fast_ter_Z
            if pow_data is None: return bandas, data[-1]
            db_data = 10 * np.log10(np.maximum(pow_data, 1e-12))
            return bandas, db_data
        elif metric == "Slow":
            pow_data = self.current_slow_oct_Z if band_type == "Barras-octavas" else self.current_slow_ter_Z
            if pow_data is None: return bandas, data[-1]
            db_data = 10 * np.log10(np.maximum(pow_data, 1e-12))
            return bandas, db_data
        elif metric == "Peak":
            db_data = self.current_peak_oct_Z if band_type == "Barras-octavas" else self.current_peak_ter_Z
            if db_data is None: return bandas, data[-1]
            return bandas, db_data
        elif metric == "Max":
            return bandas, np.max(data, axis=0) # Max desde que se inició el gráfico (history)
        elif metric == "Min":
            return bandas, np.min(data, axis=0)
        elif metric == "Leq":
            # Leq = 10 * log10( mean( 10^(L/10) ) )
            power = 10 ** (data / 10.0)
            mean_power = np.mean(power, axis=0)
            leq = 10 * np.log10(np.maximum(mean_power, 1e-12))
            return bandas, leq
        elif metric.startswith("L"):
            try:
                percentile = float(metric[1:])
                # Percentile P: el nivel superado el P% del tiempo?
                # Acustica: Lx es el nivel excedido x% del tiempo.
                # np.percentile(q) retorna el valor tal que q% son menores.
                # Lx = np.percentile(100-x)
                return bandas, np.percentile(data, 100 - percentile, axis=0)
            except:
                return bandas, data[-1]
        
        return bandas, data[-1]

    def close(self):
        try:
            if getattr(self, 'stream', None) is not None:
                if self.stream.is_active():
                    self.stream.stop_stream()
                self.stream.close()
            self.stream = None
            self.audio_disponible = False
            if hasattr(self, 'pyaudio_instance') and self.pyaudio_instance is not None:
                self.pyaudio_instance.terminate()
            self.buffer = []
        except Exception as e:
            print(f"Error al cerrar el audio: {e}")
        
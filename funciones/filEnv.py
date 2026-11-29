# --------------------------------------------------------
# %                 General Enveloped                    %
# %              with MATLAB Implementation              %
# %                                                      %
# % Author: Ing. Facundo Lopez                  17/05/21 %
# --------------------------------------------------------

import numpy as np

from funciones.filtPond import filtA, filtC

def filEnv(x, fs, gainAuxZ, gainAuxC, gainAuxA ,ATT,RLS, env):
    T = 1/fs;    #% Periodo de muestreo T.
    consAT = 1-2.7182**(-1*T/ATT) # Constante tiempo de ataque
    consRL = 1-2.7182**(-1*T/RLS) # Constante tiempo de relaje
    xZ = x                          # Aplicacion de filtro Z
    xA = filtA(x,fs)                # Aplicacion de filtro A
    xC = filtC(x,fs)                # Aplicacion de filtro C
# Para encontrar envuelta le aplico un FPB con Fc en 80Hz a la señal original 
# tal como lo recomienda el libro de Zolzer, en este caso esa informacion me la da "env"
    gainZ = np.zeros(len(x)-1) # la ganancia inicialmente es un vector de ceros
    gainC = gainZ # la ganancia inicialmente es un vector de ceros
    gainA = gainZ # la ganancia inicialmente es un vector de ceros
# debido a que nosotros trabajamos con vectores de corta duracion, siempre se esta reseteando a cero la ganancia
    gainZ[0] = gainAuxZ     
    gainC[0] = gainAuxC     
    gainA[0] = gainAuxA     
    for i in range(1, len(x)-1):
        # condicionales para filtro Z
        if np.absolute(xZ[i-1]) == env[i-1]:
            gainZ[i] = gainZ[i-1]*(1-consRL) + np.absolute(xZ[i])
        else:
            if np.absolute(xZ[i-1]) > env[i-1]:     # si la envuelta es menor a la señal entonces aplico ataque
                gainZ[i] = gainZ[i-1]*(1-consAT) + np.absolute(xZ[i]) 
            else:                                   # por el contrario aplico relaje   
                gainZ[i] = gainZ[i-1]*(1-consRL)
        # condicionale para filtro C
        if np.absolute(xC[i-1]) == env[i-1]:
            gainC[i] = gainC[i-1]*(1-consRL) + np.absolute(xC[i])
        else:
            if np.absolute(xC[i-1]) > env[i-1]:
                gainC[i] = gainC[i-1]*(1-consAT) + np.absolute(xC[i])
            else:
                gainC[i] = gainC[i-1]*(1-consRL)

        # condicionale para filtro A
        if np.absolute(xA[i-1]) == env[i-1]:
            gainA[i] = gainA[i-1]*(1-consRL) + np.absolute(xA[i])
        else:
            if np.absolute(xA[i-1]) > env[i-1]:
                gainA[i] = gainA[i-1]*(1-consAT) + np.absolute(xA[i])
            else:
                gainA[i] = gainA[i-1]*(1-consRL)

    xAInstZ = gainZ*consAT
    gainUltZ = gainZ[-1]    #envio el ultimo valor del vector de la ganancia 
    xAInstC = gainC*consAT
    gainUltC = gainC[-1]
    xAInstA = gainA*consAT
    gainUltA = gainA[-1]

    return (xAInstZ, gainUltZ, xAInstC, gainUltC, xAInstA, gainUltA)

def _envolvente(x, env, gain0, consAT, consRL, suma_en_igual):
    """Bucle de envolvente muestra a muestra (ataque/relajación).

    Equivale al bucle original con np.absolute sobre escalares, pero opera con
    floats de Python, lo que lo hace mucho más rápido (importante al analizar
    archivos importados completos).
    """
    ax = np.abs(np.asarray(x, dtype=np.float64)).tolist()
    ev = np.asarray(env, dtype=np.float64).tolist()
    n = len(ax)
    gain = [0.0] * n
    g = float(gain0)
    gain[0] = g
    kAT = 1 - consAT
    kRL = 1 - consRL
    for i in range(1, n):
        prev = ax[i-1]
        e = ev[i-1]
        if prev == e:
            g = g*kRL + ax[i] if suma_en_igual else g*kRL
        elif prev > e:
            g = g*kAT + ax[i]
        else:
            g = g*kRL
        gain[i] = g
    return np.array(gain)

def filEnvPico(x, fs, gainPico, env):
    ATT = 0.000005
    RLS = 0.000005
    T = 1/fs;    #% Periodo de muestreo T.
    consAT = 1-2.7182**(-1*T/ATT) # Constante tiempo de ataque
    consRL = 1-2.7182**(-1*T/RLS) # Constante tiempo de relaje
    # print(consAT)
    # print(consRL)
# Para encontrar envuelta le aplico un FPB con Fc en 80Hz a la señal original 
# tal como lo recomienda el libro de Zolzer, en este caso esa informacion me la da "env"
    gain = _envolvente(x, env, gainPico, consAT, consRL, suma_en_igual=True)

    x = gain*consAT
    gainUlt = gain[-1]

    return (x, gainUlt)
 
def filEnvInst(x, fs, gainInst, env):
    ATT = 0.035
    RLS = 0.75
    T = 1/fs;    #% Periodo de muestreo T.
    consAT = 1-2.7182**(-1*T/ATT) # Constante tiempo de ataque
    consRL = 1-2.7182**(-1*T/RLS) # Constante tiempo de relaje
    # print(consAT)
    # print(consRL)
# Para encontrar envuelta le aplico un FPB con Fc en 80Hz a la señal original 
# tal como lo recomienda el libro de Zolzer, en este caso esa informacion me la da "env"
    gain = _envolvente(x, env, gainInst, consAT, consRL, suma_en_igual=False)

    x = gain*consAT
    gainUlt = gain[-1]

    return (x, gainUlt)

def filEnvFast(x, fs, gainFast, env):
    ATT = 0.125
    RLS = 0.125
    T = 1/fs;    #% Periodo de muestreo T.
    consAT = 1-2.7182**(-1*T/ATT) # Constante tiempo de ataque
    consRL = 1-2.7182**(-1*T/RLS) # Constante tiempo de relaje
    # print(consAT)
    # print(consRL)
# Para encontrar envuelta le aplico un FPB con Fc en 80Hz a la señal original 
# tal como lo recomienda el libro de Zolzer, en este caso esa informacion me la da "env"
    gain = _envolvente(x, env, gainFast, consAT, consRL, suma_en_igual=False)

    x = gain*consAT
    gainUlt = gain[-1]

    return (x, gainUlt)

def filEnvSlow(x, fs, gainSlow, env):
    ATT = 1.0
    RLS = 1.0
    T = 1/fs;    #% Periodo de muestreo T.
    consAT = 1-2.7182**(-1*T/ATT) # Constante tiempo de ataque
    consRL = 1-2.7182**(-1*T/RLS) # Constante tiempo de relaje
    # print(consAT)
    # print(consRL)
# Para encontrar envuelta le aplico un FPB con Fc en 80Hz a la señal original 
# tal como lo recomienda el libro de Zolzer, en este caso esa informacion me la da "env"
    gain = _envolvente(x, env, gainSlow, consAT, consRL, suma_en_igual=False)

    x = gain*consAT
    gainUlt = gain[-1]

    return (x, gainUlt)
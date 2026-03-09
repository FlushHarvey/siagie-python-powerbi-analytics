import os
import re
import pandas as pd
import pdfplumber
try:
    import camelot
except ImportError:
    camelot = None
from pathlib import Path

def explorar_directorios(ruta_base):
    """Explora la carpeta base y encuentra todos los archivos PDF."""
    ruta = Path(ruta_base)
    # Busca recursivamente (en todas las subcarpetas) cualquier archivo que termine en .pdf
    archivos_pdf = list(ruta.rglob("*.pdf"))
    return archivos_pdf

def extraer_metadatos_ruta(ruta_archivo):
    """Extrae año, nivel, grado y sección basados en la ruta y nombre del archivo PDF."""
    # Convertir las rutas a texto y minúsculas para encontrar patrones fácilmente
    ruta_str = str(ruta_archivo).lower()
    # Extraer el nombre del archivo sin el ".pdf" (ej: "1ro A")
    nombre_archivo = ruta_archivo.stem.upper()
    
    # 1. Extraer el Año Académico (buscamos 2023, 2024, 2025 en la ruta)
    año = "Desconocido"
    match_año = re.search(r'(202\d)', ruta_str)
    if match_año:
        año = match_año.group(1)
        
    # 2. Extraer el Nivel Educativo
    nivel = "Desconocido"
    if 'inicial' in ruta_str:
        nivel = 'Inicial'
    elif 'primaria' in ruta_str:
        nivel = 'Primaria'
    elif 'secundaria' in ruta_str:
        nivel = 'Secundaria'
        
    # 3. Extraer Grado/Edad y Sección del nombre del archivo
    grado = "Desconocido"
    seccion = "U" # "U" para sección Única por defecto
    
    if nivel == 'Inicial':
        # Buscamos "3 años A", "4 AÑOS", etc.
        match_inicial = re.search(r'(\d+\s*AÑOS?)\s*([A-Z])?', nombre_archivo)
        if match_inicial:
            grado = match_inicial.group(1).strip()
            if match_inicial.group(2):
                seccion = match_inicial.group(2)
    else:
        # Buscamos "1RO A", "3ro B", etc. (primaria/secundaria)
        match_prim_sec = re.search(r'(\d+[a-zA-Z]*)\s*([A-Z])?', nombre_archivo)
        if match_prim_sec:
            grado = match_prim_sec.group(1).strip()
            if match_prim_sec.group(2):
                seccion = match_prim_sec.group(2)
            
    return año, nivel, grado, seccion

def extraer_y_limpiar_tabla(ruta_pdf):
    """Extrae las tablas del PDF usando Camelot (si está disponible) o pdfplumber como fallback."""
    datos_completos = []
    
    # 1. Usar Camelot para extraer tablas (recomendado para SIAGIE)
    lectura_exitosa = False
    if camelot is not None:
        try:
            # Se asume que SIAGIE utiliza tablas con bordes bien definidos (lattice)
            tablas_camelot = camelot.read_pdf(str(ruta_pdf), pages='all', flavor='lattice', suppress_stdout=True)
            if tablas_camelot.n > 0:
                for tabla in tablas_camelot:
                    tabla_lista = tabla.df.values.tolist()
                    tabla_limpia = [[str(celda).strip() if pd.notna(celda) else "" for celda in fila] for fila in tabla_lista]
                    datos_completos.extend(tabla_limpia)
                lectura_exitosa = True
        except Exception as e_camelot:
            pass # Si falla camelot, dejamos que continue e intente con pdfplumber
            
    # Fallback: Usar pdfplumber si no está instalado Camelot o si no encontró tablas
    if not lectura_exitosa:
        try:
            with pdfplumber.open(ruta_pdf) as pdf:
                for pagina in pdf.pages:
                    tablas = pagina.extract_tables()
                    for tabla in tablas:
                        tabla_limpia = [[str(celda).strip() if celda is not None else "" for celda in fila] for fila in tabla]
                        datos_completos.extend(tabla_limpia)
        except Exception as e_plumber:
            print(f"Error al leer {ruta_pdf.name}: {e_plumber}")
            return None

    if not datos_completos:
        return None
        
    df = pd.DataFrame(datos_completos)
    
    # 2. SEPARAR ESTUDIANTES DE ENCABEZADOS (Lógica mejorada)
    # Buscar la fila donde aparecen las primeras notas (AD, A, B, C)
    notas_validas = ['AD', 'A', 'B', 'C']
    fila_inicio = None
    
    for i, row in df.iterrows():
        if any(str(x).strip().upper() in notas_validas for x in row):
            fila_inicio = i
            break

    if fila_inicio is None:
        return None

    # estudiantes empiezan aquí
    df_estudiantes = df.iloc[fila_inicio:].copy()
    
    # encabezados están arriba
    df_encabezados = df.iloc[:fila_inicio].copy()
    
    # Quitar filas totalmente vacías (filas basura)
    df_encabezados = df_encabezados.replace("", pd.NA).dropna(how='all').fillna("")
    
    # 3. IDENTIFICAR ENCABEZADOS (Áreas y Competencias)
    df_encabezados = df_encabezados.replace("", pd.NA).ffill(axis=1).fillna("")
    
    # Extraemos nombres de las Áreas y Competencias (suelen estar en las últimas 2 filas del encabezado)
    if len(df_encabezados) >= 2:
        areas = df_encabezados.iloc[-2].tolist()
        competencias = df_encabezados.iloc[-1].tolist()
    else:
        # Fallback de seguridad si algo es diferente
        areas = ["Area General"] * df.shape[1]
        competencias = df_encabezados.iloc[-1].tolist() if not df_encabezados.empty else [f"Col{i}" for i in range(df.shape[1])]
        
    # 4. ASIGNAR NOMBRES CONCATENADOS A LAS COLUMNAS
    nombres_columnas_base = []
    
    for i in range(len(areas)):
        if i == 0: nombres_columnas_base.append("N_Orden")
        elif i == 1: nombres_columnas_base.append("DNI_Codigo")
        elif i == 2: nombres_columnas_base.append("Estudiante")
        elif i == 3: nombres_columnas_base.append("Sexo")
        else:
            # Concatenamos Área y Competencia con un símbolo "|" para dividirlas más tarde
            nombres_columnas_base.append(f"{areas[i]}|{competencias[i]}")
            
    # Ajustar longitud de columnas para evitar fallos si los datos del cuerpo tienen columnas de sobra
    if len(df_estudiantes.columns) <= len(nombres_columnas_base):
        df_estudiantes.columns = nombres_columnas_base[:len(df_estudiantes.columns)]
    else:
        faltantes = len(df_estudiantes.columns) - len(nombres_columnas_base)
        df_estudiantes.columns = nombres_columnas_base + [f"Col_Extra_{i}" for i in range(faltantes)]
        
    return df_estudiantes

def transformar_formato_largo(df_limpio, año, nivel, grado, seccion):
    """Convierte los datos horizontales en formato Tidy (una fila por cada nota y competencia)."""
    if df_limpio is None or df_limpio.empty:
        return None
        
    # Columnas que identifican al estudiante y que NO son notas
    id_vars = ["N_Orden", "DNI_Codigo", "Estudiante", "Sexo"]
    id_vars_presentes = [col for col in id_vars if col in df_limpio.columns]
    
    # Columnas donde sí están las notas (son todas aquellas a las que les pusimos un "|")
    value_vars = [col for col in df_limpio.columns if col not in id_vars and "|" in str(col)]
    
    # Realizar el Melt (Despivotar: Pasar columnas a filas)
    df_largo = df_limpio.melt(id_vars=id_vars_presentes, 
                              value_vars=value_vars,
                              var_name="Area_Competencia", 
                              value_name="Nota")
                              
    # 5. LIMPIEZA FINAL Y FILTRADO OFICIAL
    df_largo['Nota'] = df_largo['Nota'].astype(str).str.strip().str.upper()
    
    # Conservamos SOLAMENTE las filas donde exista una calificación válida en el currículo nacional
    notas_validas = ['AD', 'A', 'B', 'C']
    df_largo = df_largo[df_largo['Nota'].isin(notas_validas)]
    
    if df_largo.empty:
        return None

    # Separamos nuestra columna en dos
    df_largo[['Area', 'Competencia']] = df_largo['Area_Competencia'].str.split('|', n=1, expand=True)
    df_largo = df_largo.drop(columns=['Area_Competencia'])
    
    # Agregamos las etiquetas recolectadas del análisis del directorio y archivo
    df_largo.insert(0, 'Año', año)
    df_largo.insert(1, 'Nivel', nivel)
    df_largo.insert(2, 'Grado', grado)
    df_largo.insert(3, 'Seccion', seccion)
    
    # Descartar filas sin código o nombre que son basura
    df_largo = df_largo.dropna(subset=['DNI_Codigo', 'Estudiante'])
    
    return df_largo

def procesar_todo(ruta_base, archivo_salida="dataset_actas_ie.xlsx"):
    """Orquesta todo el proceso leyendo archivos, llamando funciones y consolidando datos."""
    print("="*60)
    print("INICIANDO EXTRACCIÓN Y PREPARACIÓN DE ACTAS SIAGIE")
    print("="*60)
    
    archivos_pdf = explorar_directorios(ruta_base)
    print(f"Explorando: {ruta_base}")
    print(f"Se encontraron: {len(archivos_pdf)} archivos PDF.\n")
    
    if len(archivos_pdf) == 0:
        print("Asegúrate de configurar la variable 'DIRECTORIO_RAIZ' correctamente.")
        return

    lista_dataframes = []
    
    for indice, ruta_pdf in enumerate(archivos_pdf, 1):
        año, nivel, grado, seccion = extraer_metadatos_ruta(ruta_pdf)
        print(f"[{indice}/{len(archivos_pdf)}] {año} | {nivel} | {grado} {seccion} -> {ruta_pdf.name}")
        
        # 1. Extracción pura del PDF
        df_limpio = extraer_y_limpiar_tabla(ruta_pdf)
        
        # 2. Transformación Tidy Data (Long Format)
        if df_limpio is not None:
            df_largo = transformar_formato_largo(df_limpio, año, nivel, grado, seccion)
            if df_largo is not None and not df_largo.empty:
                lista_dataframes.append(df_largo)
            else:
                print("   > Aviso: No contiene notas de evaluación oficiales (AD, A, B, C).")
        else:
            print("   > Advertencia: No se logró leer ninguna estructura de tabla válida.")
            
    # 3. Ensamblaje Final
    if lista_dataframes:
        print("\nUniéndolos todos los PDFs procesados en una gran tabla...")
        df_final = pd.concat(lista_dataframes, ignore_index=True)
        
        # Limpiamos saltos de línea molestos de PDF en las áreas o competencias
        df_final['Area'] = df_final['Area'].str.replace('\n', ' ').str.strip()
        df_final['Competencia'] = df_final['Competencia'].str.replace('\n', ' ').str.strip()
        
        # Orden de columnas definitivo requerido
        columnas_finales = ['Año', 'Nivel', 'Grado', 'Seccion', 'DNI_Codigo', 'Estudiante', 'Sexo', 'Area', 'Competencia', 'Nota']
        
        # Garantizamos que la salida contenga las columnas, ignorando si alguna no existiera
        columnas_disponibles = [c for c in columnas_finales if c in df_final.columns]
        df_final = df_final[columnas_disponibles]
        
        print(f"Exportando {len(df_final)} evaluaciones a Excel. Por favor espera...")
        
        try:
            df_final.to_excel(archivo_salida, index=False)
            print("="*60)
            print(f"¡ÉXITO! Dataset creado en: {os.path.abspath(archivo_salida)}")
            print("="*60)
        except Exception as e:
            print(f"Error crítico al guardar. Comprueba que el archivo Excel no esté abierto: {e}")
    else:
        print("\nEl procesamiento terminó sin poder generar ningún dato viable.")

if __name__ == "__main__":
    
    DIRECTORIO_RAIZ = r"D:\DATA SCIENCE\dashboard python + powerbi\OFICIALES" 
    
    # 2. Nombre del archivo saliente
    ARCHIVO_RESULTADO = "dataset_actas_ie.xlsx"
    
    procesar_todo(DIRECTORIO_RAIZ, ARCHIVO_RESULTADO)


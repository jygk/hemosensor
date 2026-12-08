# main.py - вывод pH и TDS на дисплей ST7735 (оптимизированная версия)
from machine import ADC, Pin, SPI
from st7735 import TFT
from sysfont import sysfont
import utime
import math
import onewire 
import ds18x20
import sys
import select
import ujson

CONFIG_FILE = "calibration.json"
# 1. НАСТРОЙКИ ДИСПЛЕЯ ST7735
SPI_SCK = 18
SPI_MOSI = 19
TFT_DC = 16
TFT_RST = 17
TFT_CS = 20
TFT_BL = 15

spi = SPI(0, baudrate=8000000, polarity=0, phase=0, 
          sck=Pin(SPI_SCK), mosi=Pin(SPI_MOSI))
tft = TFT(spi, TFT_DC, TFT_RST, TFT_CS)

backlight = Pin(TFT_BL, Pin.OUT)
backlight.value(1)

tft.init_7735(TFT.REDTAB)
tft.rotation(0)
tft.fill(TFT.BLACK)

print(f"Дисплей инициализирован. Размер: {tft.size()}")

# 2. НАСТРОЙКИ pH ДАТЧИКА
PH_PIN = 26
PH_VREF = 3.3
PH_DIVIDER_COEF = 0.5
PH_SAMPLES = 30
PH_DELAY_MS = 30
global PH_SLOPE, PH_OFFSET 
PH_SLOPE = 8.883
PH_OFFSET = -10.074

# 3. НАСТРОЙКИ TDS ДАТЧИКА
TDS_PIN = 27
TDS_VREF = 3.3
TDS_SCOUNT = 30
global TEMPERATURE, TDS_SLOPE, TDS_OFFSET
TEMPERATURE = 20
TDS_SLOPE = 530
TDS_OFFSET = 0

# 3. НАСТРОЙКИ TEMP  ДАТЧИКА
TEMP_PIN = Pin(22)
TEMP_VREF = 3.3
TEMP_SLOPE = 1
TEMP_OFFSET = 0

# 4. ИНИЦИАЛИЗАЦИЯ ДАТЧИКОВ
ph_adc = ADC(Pin(PH_PIN))
tds_sensor = ADC(TDS_PIN)
ow = onewire.OneWire(TEMP_PIN)
ds = ds18x20.DS18X20(ow)
roms = ds.scan()

analog_buffer = [0] * TDS_SCOUNT
buffer_index = 0

# 5. ПЕРЕМЕННЫЕ ДЛЯ ОТСЛЕЖИВАНИЯ ИЗМЕНЕНИЙ
last_ph_value = None
last_ph_status = None
last_tds_value = None
last_tds_status = None
last_runtime = -1

# 6. ФУНКЦИИ pH
def read_ph():
    readings = []
    for _ in range(PH_SAMPLES):
        readings.append(ph_adc.read_u16())
        utime.sleep_ms(PH_DELAY_MS)
    
    readings.sort()
    median_raw = readings[len(readings)//2]
    v_adc = median_raw * PH_VREF / 65535
    v_sensor = v_adc / PH_DIVIDER_COEF
    ph = PH_SLOPE * v_sensor + PH_OFFSET
    return ph

# 7. ФУНКЦИИ TDS
def get_median(b_array, length):
    b_tab = sorted(b_array[:length])
    if length % 2 == 1:
        return b_tab[length // 2]
    else:
        return (b_tab[length // 2 - 1] + b_tab[length // 2]) / 2

def update_tds_buffer():
    global buffer_index
    raw = tds_sensor.read_u16()
    analog_buffer[buffer_index] = raw
    buffer_index = (buffer_index + 1) % TDS_SCOUNT

def read_tds():
    median = get_median(analog_buffer, TDS_SCOUNT)
    voltage = median * TDS_VREF / 65535.0
    comp_coef = 1.0 + 0.02 * (TEMPERATURE - 25.0)
    comp_voltage = voltage / comp_coef
    tds = (133.42 * comp_voltage**3 - 255.86 * comp_voltage**2 + 857.39 * comp_voltage) * 0.5
    tds = tds*(342/TDS_SLOPE) - TDS_OFFSET
    return tds

# 6. ФУНКЦИИ TEMP
def read_temperature():
    global TEMPERATURE
    ds.convert_temp()
    utime.sleep_ms(750)
    TEMPERATURE = TEMP_SLOPE*(round(ds.read_temp(roms[0]),1))-TEMP_OFFSET

# 8. ФУНКЦИИ ДЛЯ ВЫВОДА НА ДИСПЛЕЙ (частичное обновление)
def draw_status_bar():
    """Рисует верхнюю строку статуса (один раз)"""
    tft.fillrect((0, 0), (128, 20), tft.color(0x80, 0x00, 0x00))
    tft.text((5, 5), "Water Monitor", TFT.WHITE, sysfont, 1)

def draw_pH_value(ph):
    """Выводит значение pH ТОЛЬКО если изменилось"""
    global last_ph_value, last_ph_status
    
    # Получаем статус и цвет
    if ph < 4.0:
        status = "STRONG ACID"
        color = TFT.RED
    elif ph < 5.5:
        status = "WEAK ACID"
        color = TFT.YELLOW
    elif ph < 6.5:
        status = "SLIGHT ACID"
        color = TFT.CYAN
    elif ph < 7.5:
        status = "NEUTRAL"
        color = TFT.GREEN
    elif ph < 8.5:
        status = "SLIGHT ALKALINE"
        color = TFT.CYAN
    elif ph < 10.0:
        status = "ALKALINE"
        color = TFT.BLUE
    else:
        status = "STRONG ALKALINE"
        color = TFT.BLUE
    
    # Обновляем только значение pH (если изменилось)
    ph_text = "{:.2f}".format(ph)
    if last_ph_value != ph_text:
        # Очищаем только область значения
        tft.fillrect((60, 35), (50, 25), TFT.BLACK)
        tft.text((60, 35), ph_text, TFT.WHITE, sysfont, 2)
        last_ph_value = ph_text
    
    # Обновляем только статус (если изменился)
    if last_ph_status != status:
        tft.fillrect((15, 60), (100, 15), TFT.BLACK)
        tft.text((15, 60), status, color, sysfont, 1)
        last_ph_status = status
    
    # Обновляем график pH (всегда, так как значение меняется)
    tft.fillrect((15, 75), (100, 8), TFT.GRAY)
    ph_width = int((ph / 14.0) * 100)
    tft.fillrect((15, 75), (ph_width, 8), color)

def draw_tds_value(tds):
    """Выводит значение TDS ТОЛЬКО если изменилось"""
    global last_tds_value, last_tds_status
    
    # Получаем статус
    if tds < 50:
        status = "PERFECT"
        color = TFT.GREEN
    elif tds < 150:
        status = "PURE"
        color = TFT.GREEN
    elif tds < 250:
        status = "GOOD"
        color = TFT.GREEN
    elif tds < 400:
        status = "NORMAL"
        color = TFT.YELLOW
    elif tds < 800:
        status = "POOR"
        color = TFT.YELLOW
    else:
        status = "HAZARDOUS"
        color = TFT.BLUE
    
    # Обновляем только значение TDS (если изменилось)
    tds_text = "{:.0f}".format(tds)
    if last_tds_value != tds_text:
        # Очищаем только область значения
        tft.fillrect((60, 95), (50, 25), TFT.BLACK)
        tft.text((60, 95), tds_text, TFT.WHITE, sysfont, 2)
        last_tds_value = tds_text
    
    # Обновляем только статус (если изменился)
    if last_tds_status != status:
        tft.fillrect((15, 120), (100, 15), TFT.BLACK)
        tft.text((15, 120), status, color, sysfont, 1)
        last_tds_status = status
    
    # Обновляем график TDS (всегда)
    tft.fillrect((15, 135), (100, 8), TFT.GRAY)
    tds_width = min(100, int((tds / 1000.0) * 100))
    tft.fillrect((15, 135), (tds_width, 8), color)

def draw_bottom_info():
    """Выводит нижнюю строку (обновляет только таймер при изменении)"""
    tft.fillrect((5, 153), (30, 8), tft.color(0x80, 0x00, 0x00))
    temp_text = "{:.1f}C".format(TEMPERATURE)
    tft.text((5, 153), temp_text, TFT.WHITE, sysfont, 1)

def show_splash_screen():
    """Показывает заставку при запуске"""
    tft.fill(TFT.BLACK)
    tft.text((20, 40), "Water", TFT.WHITE, sysfont, 3)
    tft.text((20, 70), "Monitor", TFT.WHITE, sysfont, 2)
    tft.text((15, 130), "Initializing...", TFT.WHITE, sysfont, 1)
    utime.sleep(2)
    tft.fill(TFT.BLACK)

def save_calibration():
    data = {
        "PH_SLOPE": PH_SLOPE,
        "TDS_SLOPE": TDS_SLOPE,
        "TEMP_SLOPE": TEMP_SLOPE,
        "PH_OFFSET": PH_OFFSET,
        "TDS_OFFSET": TDS_OFFSET,
        "TEMP_OFFSET": TEMP_OFFSET,
    }
    with open(CONFIG_FILE, "w") as f:
        ujson.dump(data,f)
    print("Калибровочные данные сохранены")

def load_calibration():
    global TDS_SLOPE, TDS_OFFSET, PH_SLOPE, PH_OFFSET
    try:
        with open(CONFIG_FILE,"r") as f:
            data = ujson.load(f)
            PH_SLOPE = data.get("PH_SLOPE", 8.883)
            TDS_SLOPE = data.get("TDS_SLOPE", 530.0)
            TEMP_SLOPE = data.get("TEMP_SLOPE", 1.0)
            PH_OFFSET = data.get("PH_OFFSET", -10.074)
            TDS_OFFSET = data.get("TDS_OFFSET", 0.0)
            TEMP_OFFSET = data.get("TEMP_OFFSET", 0.0)
    except:
        print("Калибровочный файл не найден")

# 9. ОСНОВНОЙ ЦИКЛ
print("Система pH/TDS запущена")
print(f"Дисплей: {tft.size()}")

show_splash_screen()

# Переменные для управления временем
last_tds_update = utime.ticks_ms()
last_tds_calc = utime.ticks_ms()
last_ph_measure = utime.ticks_ms()
last_display_update = utime.ticks_ms()
last_temp_measure = utime.ticks_ms()

# Интервалы
TDS_UPDATE_INTERVAL = 40
TDS_CALC_INTERVAL = 200
PH_MEASURE_INTERVAL = 2000
TEMP_MEASURE_INTERVAL = 3000
DISPLAY_UPDATE_INTERVAL = 200 

# Текущие значения
current_ph = 7.0
current_tds = 0.0

# Рисуем статическую рамку (только один раз)
draw_status_bar()
tft.text((15, 35), "pH:", TFT.WHITE, sysfont, 2)      # Статическая надпись
tft.text((15, 95), "TDS:", TFT.WHITE, sysfont, 2)     # Статическая надпись
#tft.text((100, 100), "ppm", TFT.WHITE, sysfont, 1)    # Статическая надпись
tft.fillrect((0, 152), (128, 8), tft.color(0x80, 0x00, 0x00))            # Нижняя полоса

def show_menu():
    print('\n----------menu----------')
    print("1 - Изменить параметр углового коэффициента TDS_SLOPE")
    print("2 - Изменить параметры смещения TDS_OFFSET")
    print("3 - Изменить параметры углового коэффициента PH_SLOPE")
    print("4 - Изменить параметры смещения PH_OFFSET")
    print("5 - Изменить параметры углового коэффициента TEMP_SLOPE")
    print("6 - Изменить параметры смещения TEMP_OFFSET")
    print("7 - Вывести текущие коэффициенты")
    print("0 - Повторить вывод меню")

def check_console():
    global TDS_SLOPE, TDS_OFFSET, PH_SLOPE, PH_OFFSET, TEMP_SLOPE, TEMP_OFFSET
    try:
        if select.select([sys.stdin],[],[],0)[0]:
            cmd = int(sys.stdin.readline())
            upd = 0
            if cmd == 1:
                print("Текущий коэффициент TDS_SLOPE:", TDS_SLOPE)
                print("Введите новый коэффициент TDS_SLOPE")
                try:
                    val = float(sys.stdin.readline())
                    TDS_SLOPE = val
                    print("Новый коэффициент TDS_SLOPE:", TDS_SLOPE)
                    upd = 1
                except:
                    print("\nНекорректно введены данные")
                    show_menu()
            elif cmd == 2:
                print("Текущий коэффициент TDS_OFFSET:", TDS_OFFSET)
                print("Введите новый коэффициент TDS_OFFSET")
                try:
                    val = float(sys.stdin.readline())
                    TDS_OFFSET = val
                    print("Новый коэффициент TDS_OFFSET:", TDS_OFFSET)
                    upd = 1
                except:
                    print("\nНекорректно введены данные")
                    show_menu()
            elif cmd == 3:
                print("Текущий коэффициент PH_SLOPE:", PH_SLOPE)
                print("Введите новый коэффициент PH_SLOPE")
                try:
                    val = float(sys.stdin.readline())
                    PH_SLOPE = val
                    print("Новый коэффициент PH_SLOPE:", PH_SLOPE)
                    upd = 1
                except:
                    print("\nНекорректно введены данные")
                    show_menu()
            elif cmd == 4:
                print("Текущий коэффициент PH_OFFSET:", PH_OFFSET)
                print("Введите новый коэффициент PH_OFFSET")
                try:
                    val = float(sys.stdin.readline())
                    PH_OFFSET = val
                    print("Новый коэффициент PH_OFFSET:", PH_OFFSET)
                    upd = 1
                except:
                    print("\nНекорректно введены данные")
                    show_menu()
            elif cmd == 5:
                print("Текущий коэффициент TEMP_SLOPE:", TEMP_SLOPE)
                print("Введите новый коэффициент TEMP_SLOPE")
                try:
                    val = float(sys.stdin.readline())
                    TEMP_SLOPE = val
                    print("Новый коэффициент TEMP_SLOPE:", TEMP_SLOPE)
                    upd = 1
                except:
                    print("\nНекорректно введены данные")
                    show_menu()
            elif cmd == 6:
                print("Текущий коэффициент TEMP_OFFSET:", TEMP_OFFSET)
                print("Введите новый коэффициент TEMP_OFFSET")
                try:
                    val = float(sys.stdin.readline())
                    TEMP_OFFSET = val
                    print("Новый коэффициент TEMP_OFFSET:",TEMP_OFFSET)
                    upd = 1
                except:
                    print("\nНекорректно введены данные")
                    show_menu()
            elif cmd == 7:
                print("Текущий коэффициент TDS_SLOPE:", TDS_SLOPE)
                print("Текущий коэффициент TDS_OFFSET:", TDS_OFFSET)
                print("Текущий коэффициент PH_SLOPE:", PH_SLOPE)
                print("Текущий коэффициент PH_OFFSET:", PH_OFFSET)
                print("Текущий коэффициент TEMP_SLOPE:", TEMP_SLOPE)
                print("Текущий коэффициент TEMP_OFFSET:", TEMP_OFFSET)
            elif cmd == 0:
                show_menu()
            if upd == 1:
                save_calibration()
    except:
        print("\nНекорректно введен номер команды")

load_calibration()
show_menu()
# Счетчик для отладки
loop_count = 0

while True:
    now = utime.ticks_ms()
    # 1. Обновление буфера TDS
    if utime.ticks_diff(now, last_tds_update) >= TDS_UPDATE_INTERVAL:
        last_tds_update = now
        update_tds_buffer()
    
    # 2. Пересчет TDS
    if utime.ticks_diff(now, last_tds_calc) >= TDS_CALC_INTERVAL:
        last_tds_calc = now
        current_tds = read_tds()
    
    # 3. Измерение pH
    if utime.ticks_diff(now, last_ph_measure) >= PH_MEASURE_INTERVAL:
        last_ph_measure = now
        current_ph = read_ph()
    
    # 1. Обновление буфера TDS
    if utime.ticks_diff(now, last_temp_measure) >= TEMP_MEASURE_INTERVAL:
        last_temp_measure = now
        read_temperature()
    
    # 4. Обновление дисплея (только измененные части)
    if utime.ticks_diff(now, last_display_update) >= DISPLAY_UPDATE_INTERVAL:
        last_display_update = now
        draw_pH_value(current_ph)
        draw_tds_value(current_tds)
        draw_bottom_info()
    
    loop_count += 1
    check_console()
    utime.sleep_ms(10)
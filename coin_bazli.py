import os
import requests
from datetime import datetime, timedelta
import locale
import pytz
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

# Türkçe dil ayarı
locale.setlocale(locale.LC_TIME, 'tr_TR.UTF-8')

# UTC zaman dilimi
utc = pytz.UTC

proxy_host = "dc.nl-pr.proxies.gg"
proxy_port = 8080
proxy_user = "YOUR_PROXY_USER"
proxy_pass = "YOUR_PROXY_PASSWORD"
proxy = f"{proxy_user}:{proxy_pass}@{proxy_host}:{proxy_port}"

# Kilit mekanizması
lock = threading.Lock()

# Veri çekme fonksiyonu
def fetch_data(symbol, interval, start_time, end_time, limit=1000, max_retries=50):
    url = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval={interval}&startTime={int(start_time.timestamp() * 1000)}&endTime={int(end_time.timestamp() * 1000)}&limit={limit}"
    proxies_dict = {
        'http': f'http://{proxy}',
        'https': f'http://{proxy}',
    }
    for attempt in range(max_retries):
        try:
            response = requests.get(url, proxies=proxies_dict, timeout=60)
            response.raise_for_status()
            data = response.json()
            if not data:
                print(f"{symbol} için veri yok veya veri alınamadı. Deneme: {attempt + 1}/{max_retries}")
                break
            if data:
                print(f"{symbol} için veri alındı. Deneme: {attempt + 1}/{max_retries}")
                return data
        except requests.exceptions.RequestException as e:
            print(f"Proxy {proxy} ile bağlantı başarısız: {e} - Deneme: {attempt + 1}/{max_retries}")
            
    return None

# Kripto verilerini çekme fonksiyonu
def get_crypto_data(symbol, interval, start_time, end_time, limit=1000):
    all_data = []
    current_start_time = start_time - timedelta(minutes=1)
    intervals = []
    
    interval_minutes = {
        "1m": 1,
        "3m": 3,
        "5m": 5,
        "15m": 15,
        "30m": 30,
        "1h": 60,
        "2h": 120,
        "4h": 240,
        "6h": 360,
        "8h": 480,
        "12h": 720,
        "1d": 1440,
        "3d": 4320,
        "1w": 10080,
        "1M": 43200
    }

    interval_duration = interval_minutes[interval] * limit

    while current_start_time < end_time:
        next_end_time = current_start_time + timedelta(minutes=interval_duration)
        if next_end_time > end_time:
            next_end_time = end_time
        intervals.append((symbol, interval, current_start_time, next_end_time, limit))
        current_start_time = next_end_time

    with ThreadPoolExecutor() as executor:
        results = executor.map(lambda p: fetch_data(*p), intervals)
        print(f"{symbol} için {len(intervals)} aralıkta veri alınıyor...")

    for result in results:
        if not result or (isinstance(result, dict) and result.get('code')):
            with open("error_log.txt", "a") as log_file:
                log_file.write(f"{symbol} için veri alınamadı. Yanıt: {result}\n")
            continue
        all_data.extend(result)

    formatted_data = [{
        "Zaman Damgası": datetime.utcfromtimestamp(item[0] / 1000).replace(tzinfo=pytz.utc).strftime('%Y-%m-%d %H:%M:%S UTC'),
        "Açılış": float(item[1]),
        "Yüksek": float(item[2]),
        "Düşük": float(item[3]),
        "Kapanış": float(item[4]),
        "Hacim": float(item[5])
    } for item in all_data]

    if formatted_data:
        print(f"{symbol} için veri aralığı: {formatted_data[0]['Zaman Damgası']} - {formatted_data[-1]['Zaman Damgası']}")

    return formatted_data

# Fiyat değişikliklerini kontrol etme fonksiyonu
def check_price_changes(data, initial_price, position, start_time, values, max_adjustments):
    percentage_change = values['PERCENTAGE_CHANGE']
    sl_percentage = values['SL_PERCENTAGE']
    tp_percentage = values['TP_PERCENTAGE']
    ilk_ort_percentage = values['ILK_ORT_PERCENTAGE']
    yatırım_katsayıları = values['YATIRIM_KATSAYILARI']

    adjustments = []
    tp_achieved_message = None
    sl_price = None
    tp_price = None
    new_average_entry_price = initial_price
    adjustment_count = 0
    is_direct_tp = False
    result_message = None
    tp_achieved_date = None

    total_invested = 20 * 20  # Başlangıç yatırımı ve kaldıraç
    total_coins = total_invested / initial_price

    for entry in data:
        date = entry['Zaman Damgası']
        open_price = entry['Açılış']
        high_price = entry['Yüksek']
        low_price = entry['Düşük']
        close_price = entry['Kapanış']
        
        # İlk TP fiyatı
        initial_tp_price = new_average_entry_price * (1 + tp_percentage / 100) if position.lower() == 'long' else new_average_entry_price * (1 - tp_percentage / 100)
        
        # Anlık TP tetiklemesi
        if adjustment_count == 0 and (
            (position.lower() == 'long' and (open_price >= initial_tp_price or high_price >= initial_tp_price or close_price >= initial_tp_price)) or
            (position.lower() == 'short' and (open_price <= initial_tp_price or low_price <= initial_tp_price or close_price <= initial_tp_price))):
            result_message = f'{entry["Zaman Damgası"]} tarihinde TP tetiklendi (fiyat: {close_price})'
            print(result_message)
            is_direct_tp = True
            tp_achieved_date = datetime.strptime(entry["Zaman Damgası"], '%Y-%m-%d %H:%M:%S UTC').replace(tzinfo=pytz.utc)
            return 'TP GELDİ', adjustments, result_message, tp_achieved_date, is_direct_tp

        # İlk giriş fiyatına göre düzeltme fiyatlarını hesaplayın
        first_adjustment_price = initial_price * (1 + percentage_change / 100) if position.lower() == 'short' else initial_price * (1 - percentage_change / 100)
        second_adjustment_price = initial_price * (1 + 2 * percentage_change / 100) if position.lower() == 'short' else initial_price * (1 - 2 * percentage_change / 100)

        adjustment_price = first_adjustment_price if adjustment_count == 0 else second_adjustment_price
        print(f"Gerekli Düzeltme Fiyatı: {adjustment_price:.6f}")

        if adjustment_count < max_adjustments and (
            (position.lower() == 'long' and (open_price <= adjustment_price or low_price <= adjustment_price or close_price <= adjustment_price)) or 
            (position.lower() == 'short' and (open_price >= adjustment_price or high_price >= adjustment_price or close_price >= adjustment_price))):
            
            new_average_entry_price, total_invested, total_coins = calculate_new_average_entry_price(total_invested, total_coins, 20, 20, adjustment_price, yatırım_katsayıları[adjustment_count])
            adjustment_count += 1
            adjustments.append(f'{adjustment_count}. ORTALAMA DÜZELTME YAPILDI: {adjustment_price:.6f} | Ortalama düzeltme tarihi: {date} | Yeni giriş fiyatı: {new_average_entry_price:.6f}')

            sl_price = new_average_entry_price * (1 - sl_percentage / 100) if position.lower() == 'long' else new_average_entry_price * (1 + sl_percentage / 100)
            tp_price = new_average_entry_price * (1 + ilk_ort_percentage / 100) if position.lower() == 'long' else new_average_entry_price * (1 - ilk_ort_percentage / 100)
            print(f"SL fiyatı: {sl_price:.6f}, TP fiyatı: {tp_price:.6f}")
            continue

        # Anlık TP tetiklemesi düzeltmeler sonrası
        if adjustment_count > 0 and (
            (position.lower() == 'long' and (open_price >= tp_price or high_price >= tp_price or close_price >= tp_price)) or
            (position.lower() == 'short' and (open_price <= tp_price or low_price <= tp_price or close_price <= tp_price))):
            result_message = f'{entry["Zaman Damgası"]} tarihinde TP tetiklendi (fiyat: {close_price})'
            print(result_message)
            tp_achieved_date = datetime.strptime(entry["Zaman Damgası"], '%Y-%m-%d %H:%M:%S UTC').replace(tzinfo=pytz.utc)
            return 'TP GELDİ', adjustments, result_message, tp_achieved_date, False

        # Anlık SL tetiklemesi
        if adjustment_count >= max_adjustments and (
            (position.lower() == 'long' and (open_price <= sl_price or low_price <= sl_price or close_price <= sl_price)) or
            (position.lower() == 'short' and (open_price >= sl_price or high_price >= sl_price or close_price >= sl_price))):
            result_message = f'{entry["Zaman Damgası"]} tarihinde SL tetiklendi (fiyat: {close_price})'
            print(result_message)
            exit_date = datetime.strptime(entry["Zaman Damgası"], '%Y-%m-%d %H:%M:%S UTC').replace(tzinfo=pytz.utc)
            tp_achieved_message = f"{exit_date.strftime('%d/%m/%Y %H.%M')} tarihinde SL tetiklendi (fiyat: {close_price})"
            return 'SL GELDİ', adjustments, tp_achieved_message, exit_date, False

    print("Döngü tamamlandı.")
    if adjustment_count > 0:
        return 'SL GELMEDİ', adjustments, None, datetime.strptime(data[-1]['Zaman Damgası'], '%Y-%m-%d %H:%M:%S UTC').replace(tzinfo=pytz.utc), False
    return 'ORTALAMA DÜZELTME YAPILMADI', adjustments, None, None, False

# Yeni ortalama giriş fiyatını hesaplama fonksiyonu
def calculate_new_average_entry_price(total_invested, total_coins, initial_investment, leverage, adjustment_price, katsayı):
    additional_investment = initial_investment * katsayı * leverage
    new_coins = additional_investment / adjustment_price
    total_invested += additional_investment
    total_coins += new_coins
    new_average_entry_price = total_invested / total_coins

    return new_average_entry_price, total_invested, total_coins

# Sonuçları kaydetme fonksiyonu
def save_results(symbol, results, results_dir):
    coin_result_file = os.path.join(results_dir, f"{symbol}_sonuc.txt")
    with open(coin_result_file, 'w', encoding='utf-8') as file:
        for result in results:
            file.write(result['output_line'])

        # İstatistikleri yazma
        stats = generate_statistics(results)
        file.write("\nİSTATİSTİKLER:\n")
        for stat in stats[0]:
            file.write(stat + '\n')

# Sonuç istatistiklerini oluşturma fonksiyonu
def generate_statistics(results):
    tp_after_adjustments = [0, 0]
    sl_after_adjustments = [0, 0]
    direct_tp_count = 0
    sl_count = 0

    for result in results:
        adjustments = result['adjustments']
        adjustment_len = len(adjustments)

        if result['result'] == 'SL GELDİ':
            sl_count += 1
        if result['result'] == 'TP GELDİ':
            if adjustment_len == 0:
                direct_tp_count += 1
            elif adjustment_len == 1:
                tp_after_adjustments[0] += 1
            elif adjustment_len == 2:
                tp_after_adjustments[1] += 1

    stats = [
        f"DİREKT TP: {direct_tp_count}",
        f"1. ORTALAMA DÜZELTME SONRASI TP SAYISI: {tp_after_adjustments[0]}",
        f"2. ORTALAMA DÜZELTME SONRASI TP SAYISI: {tp_after_adjustments[1]}",
        f"SL SAYISI: {sl_count}",
    ]

    return stats, direct_tp_count, tp_after_adjustments[0], tp_after_adjustments[1], sl_count

# Coin bazlı işlemleri işleme fonksiyonu
def process_coin(input_data, value_lists, results):
    input_data = input_data.strip()
    if not input_data:
        return
    
    parts = input_data.split(' - ')
    timestamp_str = parts[0]
    symbol_info = parts[1].split(' | ')
    symbol = symbol_info[0].strip()
    position_info = symbol_info[1].split(' : ')[1].strip().lower()

    start_time = datetime.strptime(timestamp_str, '%Y-%m-%d %H:%M:%S')
    start_time = pytz.utc.localize(start_time)
    
    end_time = start_time + timedelta(days=30)
    interval = '1m'

    # API'den mum verilerini çekiyoruz
    data = get_crypto_data(symbol, interval, start_time, end_time)
    
    if not data:  # Verinin boş olup olmadığını kontrol edin
        print(f'{symbol} için veri alınamadı')
        with open("error_log.txt", "a") as log_file:
            log_file.write(f"{symbol} için veri alınamadı. Yanıt: {data}\n")
        return  # Eğer veri boşsa bu coin'i atlayın
    
    # En yakın mumu buluyoruz, burada start_time ve closest_data zamanını karşılaştırarak doğru mumu aldığımızdan emin olacağız
    closest_data = min(data, key=lambda x: abs(datetime.strptime(x["Zaman Damgası"], '%Y-%m-%d %H:%M:%S UTC').replace(tzinfo=pytz.utc) - start_time))

    # Eğer en yakın mumun zamanı start_time'a eşit değilse, bir önceki mumu alın
    closest_mum_time = datetime.strptime(closest_data["Zaman Damgası"], '%Y-%m-%d %H:%M:%S UTC').replace(tzinfo=pytz.utc)
    if closest_mum_time > start_time:
        closest_data = data[data.index(closest_data) - 1]

    # En yakın mumu bulduktan sonra zamanını ve fiyatlarını kontrol edelim
    print(f"Seçilen mum: {closest_data['Zaman Damgası']} - Açılış: {closest_data['Açılış']} - Kapanış: {closest_data['Kapanış']}")

    # Saniyeyi kontrol edip, açılış veya kapanış fiyatını alıyoruz
    entry_second = start_time.second
    if entry_second >= 30:
        initial_price = closest_data["Kapanış"]  # Kapanış fiyatı
    else:
        initial_price = closest_data["Açılış"]  # Açılış fiyatı

    print(f'{symbol} için başlangıç fiyatı ({closest_data["Zaman Damgası"]}): {initial_price}')
    
    # Pozisyon tipine göre işlemler
    if position_info == 'bottom':
        position_type = 'LONG'
        print(f'{symbol} için long pozisyona giriliyor')
    elif position_info == 'top':
        position_type = 'SHORT'
        print(f'{symbol} için short pozisyona giriliyor')
    
    # Diğer işlemler
    has_valid_results = False  # Geçerli bir sonuç olup olmadığını takip eder
    
    for idx, values in enumerate(value_lists, start=1):
        result, adjustments, tp_achieved_message, end_time, is_direct_tp = check_price_changes(
            data, initial_price, position_type, start_time, values, max_adjustments=2
        )

        # TP veya SL gerçekleşmişse, sonuçları kaydedin
        if result == 'TP GELDİ' or result == 'SL GELDİ':
            has_valid_results = True

            entry_date = start_time.strftime('%d/%m/%Y %H.%M.%S')

            output_line = f'{symbol} | GİRİŞ TARİHİ : {entry_date} | {position_type} | GİRİŞ FİYATI : {initial_price} | {result}'
            
            if tp_achieved_message:
                exit_date = end_time.strftime('%d/%m/%Y %H.%M')
                tp_achieved_message = tp_achieved_message.replace(end_time.strftime('%d %B %Y %H.%M'), exit_date)
                output_line += f' | {tp_achieved_message}'
            
            if adjustments:
                adjustments_str = ", ".join(adjustments)
                output_line += f' | {adjustments_str}'
            else:
                output_line += " | Ortalama düzeltme yapılmadı"
            
            if is_direct_tp:
                output_line += " | DİREKT TP"
            elif result == 'TP GELDİ':
                if len(adjustments) == 1:
                    output_line += " | 1.ORTALAMADAN SONRA TP"
                elif len(adjustments) == 2:
                    output_line += " | 2.ORTALAMADAN SONRA TP"
            elif result == 'SL GELDİ':
                if len(adjustments) == 2:
                    output_line += " | 2.ORTALAMADAN SONRA SL"

            if end_time:
                duration = end_time - start_time
                output_line += f" | İşlem Süresi : {duration}"
            
            output_line += '\n'
            print(output_line.strip())

            # Sonuçları kaydetme
            with lock:
                results.append({
                    'symbol': symbol,
                    'adjustments': adjustments,
                    'tp_achieved_message': tp_achieved_message,
                    'result': result,
                    'start_time': start_time,
                    'end_time': end_time,
                    'position_type': position_type,
                    'is_direct_tp': is_direct_tp,
                    'output_line': output_line
                })

        elif idx == 1 and not has_valid_results:
            print(f"{symbol} için geçerli sonuç yok, diğer value listelere geçilmiyor.")
            break

    # Eğer geçerli bir sonuç yoksa, veri yazma işlemi yapılmaz
    if not has_valid_results:
        print(f"{symbol} için geçerli sonuç yok, veri yazılmadı.")

# Coin dosyalarını işleme fonksiyonu
def process_coin_file(coin_file, value_lists, results_dir):
    symbol = os.path.basename(coin_file).split('.')[0]  # Coin adını txt dosyasından çıkarıyoruz
    with open(coin_file, 'r', encoding='utf-8') as file:
        input_data = file.readlines()

    results = []
    
    # Coin bazlı backtest işlemi
    for input_line in input_data:
        process_coin(input_line.strip(), value_lists, results)
    
    # Sonuçları kaydetme
    save_results(symbol, results, results_dir)

    # İstatistikleri geri döndür
    return generate_statistics(results)

def main():
    coin_files_dir = '.'  # Coin txt dosyalarının olduğu dizin
    results_dir = 'SONUCLAR'  # Sonuçların kaydedileceği dizin
    os.makedirs(results_dir, exist_ok=True)  # SONUCLAR dizinini oluştur

    coin_files = [os.path.join(coin_files_dir, file) for file in os.listdir(coin_files_dir) if file.endswith('.txt')]

    value_lists = [
        {
            "PERCENTAGE_CHANGE": 3.5, 
            "SL_PERCENTAGE": 1.8, 
            "TP_PERCENTAGE": 1.1, 
            "ILK_ORT_PERCENTAGE": 1.1, 
            "YATIRIM_KATSAYILARI": [5,10]
        },     ]

    genel_durum = []

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {executor.submit(process_coin_file, coin_file, value_lists, results_dir): coin_file for coin_file in coin_files}

        for future in as_completed(futures):
            coin_file = futures[future]
            try:
                stats, direct_tp, tp1, tp2, sl = future.result()
                genel_durum.append((os.path.basename(coin_file).split('.')[0], direct_tp, tp1, tp2, sl))
            except Exception as e:
                print(f"{coin_file} işlenirken hata oluştu: {e}")

    # Genel durum raporunu oluşturma
    genel_durum_file = 'genel-durum.txt'
    with open(genel_durum_file, 'w', encoding='utf-8') as file:
        for coin, direct_tp, tp1, tp2, sl in genel_durum:
            toplam_islem_sayisi = direct_tp + tp1 + tp2 + sl  # Toplam işlem sayısı

            direct_tp_profit = direct_tp * 2.2
            tp1_profit = tp1 * 13.5
            tp2_profit = tp2 * 35
            sl_loss = sl * 57.5
            toplam_kar_zarar = direct_tp_profit + tp1_profit + tp2_profit - sl_loss

            file.write(f"{coin} | Toplam İşlem Sayısı : {toplam_islem_sayisi} | Direkt TP : {direct_tp} | 1.Ortalama : {tp1} | 2.ortalama : {tp2} | SL : {sl} | Kar/Zarar : {toplam_kar_zarar}$   \n")

if __name__ == '__main__':
    main()

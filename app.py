from flask import Flask, render_template, request, send_file
import pdfplumber
import pandas as pd
import re
import os
import tempfile

app = Flask(__name__)

# determine base directory so data paths are absolute
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FOLDER = os.path.join(BASE_DIR, "data")  # PDF klasörlerinin bulunduğu ana klasör

def analiz_et(yil, donem, egitim_turu, aranan_kod):
    # Determine which periods to search
    donemler = []

    if donem == "all":
        # Scan data folder for available periods with format yil_donem
        try:
            items = os.listdir(DATA_FOLDER)
            for item in items:
                item_path = os.path.join(DATA_FOLDER, item)
                if os.path.isdir(item_path) and item.startswith(f"{yil}_"):
                    # Extract donem number from folder name (e.g., "2025_1" -> "1")
                    parts = item.split("_")
                    if len(parts) == 2 and parts[1].isdigit():
                        donemler.append(parts[1])
            donemler.sort()  # Sort numerically
        except Exception as e:
            print(f"Error scanning data folder: {e}")
            return []
    else:
        donemler = [donem]
    
    final_list = []
    
    for donem_val in donemler:
        # PDF file paths - PDFs are directly in yil_donem folder
        klasor = os.path.join(DATA_FOLDER, f"{yil}_{donem_val}")
        tablo2_yolu = os.path.join(klasor, "tablo2.pdf")
        minmax_yolu = os.path.join(klasor, "minmax.pdf")

        # skip the period if PDF files are missing
        if not os.path.exists(tablo2_yolu) or not os.path.exists(minmax_yolu):
            print(f"Skipping period {donem_val}: missing files")
            continue  # skip if PDFs don't exist for this period

        # 1️⃣ Extract scores from Min-Max PDF
        puan_verileri = {}
        try:
            with pdfplumber.open(minmax_yolu) as pdf:
                for page in pdf.pages:
                    table = page.extract_table()
                    if table:
                        for row in table:
                            clean_row = [str(c).strip() if c else "" for c in row]
                            if clean_row and len(clean_row[0]) == 9 and clean_row[0].isdigit():
                                kod = clean_row[0]
                                puan_verileri[kod] = {
                                    "Kontenjan": clean_row[3],
                                    "Min_Puan": clean_row[-2],
                                    "Max_Puan": clean_row[-1]
                                }
        except Exception as e:
            print(f"Error reading minmax PDF {minmax_yolu}: {e}")
            continue
        print(f"puan_verileri count={len(puan_verileri)} for period {donem_val}")

        # 2️⃣ Find code in Tablo2
        with pdfplumber.open(tablo2_yolu) as pdf:
            for page in pdf.pages:
                table = page.extract_table()
                if table:
                    for row in table:
                        row_text = " ".join([str(c) for c in row if c]).replace('\n', ' ')
                        if aranan_kod in row_text:
                            kod_match = re.search(r'(\d{9})', row_text)
                            if kod_match:
                                kod = kod_match.group(1)
                                if kod in puan_verileri:
                                    il = str(row[3]).split('\n')[0] if len(row) > 3 else ""
                                    ilce = str(row[4]).split('\n')[0] if len(row) > 4 else ""
                                    if "SÖZLEŞMELİ" in il or "PERSONEL" in il:
                                        il = str(row[4]).split('\n')[0] if len(row) > 4 else il
                                        ilce = str(row[5]).split('\n')[0] if len(row) > 5 else "MERKEZ"

                                    final_list.append({
                                        "ÖSYM Kodu": kod,
                                        "Kayıt no": str(row[1]).split('\n')[0],
                                        "Kurum": str(row[2]).replace('\n', ' '),
                                        "Pozisyon": il.strip(),
                                        "İl": ilce.strip(),
                                        "Kontenjan": puan_verileri[kod]["Kontenjan"],
                                        "Min Puan": puan_verileri[kod]["Min_Puan"],
                                        "Max Puan": puan_verileri[kod]["Max_Puan"]
                                    })
    
    return final_list

# Flask route
@app.route("/", methods=["GET", "POST"])
def index():
    tablo = []
    excel_path = None
    sort_by = None
    sort_order = None
    if request.method == "POST":
        yil = request.form.get("yil")
        donem = request.form.get("donem")
        egitim_turu = request.form.get("egitim")
        kod = request.form.get("kod")

        sort_by = request.form.get("sort_by") or None
        sort_order = request.form.get("sort_order") or "asc"

        print(f"POST received: yil={yil}, donem={donem}, egitim={egitim_turu}, kod={kod}, sort_by={sort_by}, sort_order={sort_order}")
        tablo = analiz_et(yil, donem, egitim_turu, kod)

        # apply sorting if requested and results exist
        if tablo and sort_by:
            reverse = (sort_order == "desc")
            try:
                tablo = sorted(tablo, key=lambda r: float(r.get(sort_by, 0)) if r.get(sort_by) not in (None, "") else 0, reverse=reverse)
            except ValueError:
                # fallback to string sort
                tablo = sorted(tablo, key=lambda r: r.get(sort_by, ""), reverse=reverse)

        if tablo:
            # Geçici Excel oluştur
            df = pd.DataFrame(tablo)
            temp = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
            df.to_excel(temp.name, index=False)
            excel_path = temp.name
        # temizleme: eski geçici dosyaların birikmesini engelle
        # (basit bir yaklaşım, prod ortamında daha sağlam strateji gerekir)
        if excel_path:
            base = os.path.basename(excel_path)
            for fn in os.listdir(tempfile.gettempdir()):
                if fn.endswith('.xlsx') and fn != base:
                    try:
                        os.remove(os.path.join(tempfile.gettempdir(), fn))
                    except Exception:
                        pass

        # AJAX isteği için sadece sonuç parçasını döndür
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return render_template("_results.html", tablo=tablo, excel_path=excel_path)

    return render_template("index.html", tablo=tablo, excel_path=excel_path,
                           sort_by=sort_by, sort_order=sort_order)

@app.route("/download/<path:excel_path>")
def download(excel_path):
    return send_file(excel_path, as_attachment=True)
if __name__ == "__main__":
    app.run(debug=True)
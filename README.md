
# 📦 Simplygon LOD Tool

A GUI-based Python tool that automates Level of Detail (LOD) generation using [Simplygon 10](https://www.simplygon.com/) with advanced modular seam handling and mesh repair options.

---

## 🧰 Requirements

- **Python 3.9+** (64-bit)
- **Simplygon 10 SDK** installed and licensed
- **pip** installed (comes with Python)

---

## 📁 Setup Instructions

1. **Clone or Download the Repository:**

   ```bash
   git clone https://github.com/your-username/your-repo.git
   cd your-repo
   ```
2. **Install Dependencies:**

   Use the provided `requirements.txt` file:

   ```bash
   pip install -r requirements.txt
   ```

   > 📝 Make sure Simplygon Python bindings (`simplygon10`) are correctly installed and accessible in your Python environment.
   >
3. **Ensure Simplygon SDK is Available:**

   The script uses:

   ```python
   from simplygon10 import Simplygon, simplygon_loader
   ```

   This requires that:

   - `Simplygon 10` is properly installed
   - The SDK's Python bindings are correctly registered or placed in your Python `site-packages` or accessible via `PYTHONPATH`

   You can test it in Python:

   ```python
   from simplygon10 import simplygon_loader
   sg = simplygon_loader.init_simplygon()
   ```

---

## 🚀 Running the Tool

Run the GUI using:

```bash
python SimplygonCustom.py
```

This will launch a user-friendly interface where you can:

- Load your base scene (OBJ, FBX, or GLB)
- Configure LOD levels and reduction settings
- Automatically generate or load modular seams
- Export multiple LODs with tagging and repair options

---

## 📸 Features

- GUI with **Tkinter**
- Seamless **LOD generation** via Simplygon SDK
- **Modular seam analysis and export**
- Support for:
  - Normal repair
  - Part removal
  - T-junction fixing
  - Vertex welding
- Exports `.glb` files with custom `extras` metadata

---

## 📁 File Overview

| File                   | Description                         |
| ---------------------- | ----------------------------------- |
| `SimplygonCustom.py` | Main script with GUI and processing |
| `requirements.txt`   | Python packages to install          |

---

## ⚠️ Notes

- You **must have a valid Simplygon 10 license** to use this tool.
- The script will exit with a clear error if required libraries are missing.

---

## ✅ Tested With

- Python 3.10
- Simplygon 10.1+
- Windows 10/11 (64-bit)

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).

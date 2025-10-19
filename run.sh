#!/bin/bash

# GPS Tracker Video Converter - Скрипт запуска

# Проверяем, что виртуальное окружение существует
if [ ! -d "venv" ]; then
    echo "Создаем виртуальное окружение..."
    python3 -m venv venv
fi

# Активируем виртуальное окружение
source venv/bin/activate

# Проверяем, установлены ли зависимости
if ! python -c "import gpxpy, cv2, numpy, requests, PIL" 2>/dev/null; then
    echo "Устанавливаем зависимости..."
    pip install gpxpy opencv-python numpy requests Pillow
fi

# Запускаем программу с переданными аргументами
python gps_converter.py "$@" 

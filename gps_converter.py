#!/usr/bin/env python3
"""
GPS Tracker Video Converter

Консольная утилита для визуализации GPS треков в виде видео MP4.
"""

import sys
import os
import argparse
import gpxpy
import cv2
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont
import math
import time
from datetime import datetime, timedelta
from typing import List, Tuple, Optional
import tempfile


class WindData:
    """Класс для представления данных о ветре"""
    def __init__(self, speed: float, direction: float, gusts: float = None, timestamp: datetime = None):
        self.speed = speed  # Скорость ветра в м/с
        self.direction = direction  # Направление ветра в градусах
        self.gusts = gusts  # Порывы ветра в м/с
        self.timestamp = timestamp


class GPSTrackPoint:
    """Класс для представления точки GPS трека"""
    def __init__(self, lat: float, lon: float, elevation: float = 0, timestamp: datetime = None, course: float = None):
        self.lat = lat
        self.lon = lon
        self.elevation = elevation
        self.timestamp = timestamp
        self.course = course
        self.speed_kmh = 0.0
        self.max_speed_kmh = 0.0  # Максимальная скорость за период
        self.wind_data = None  # Данные о ветре для этой точки


class GPSTrack:
    """Класс для работы с GPS треком"""
    
    def __init__(self, gpx_file: str):
        self.points: List[GPSTrackPoint] = []
        self.load_gpx(gpx_file)
        self.calculate_speeds()
    
    def load_gpx(self, gpx_file: str):
        """Загружает данные из GPX файла"""
        try:
            with open(gpx_file, 'r', encoding='utf-8') as f:
                gpx = gpxpy.parse(f)
            
            for track in gpx.tracks:
                for segment in track.segments:
                    for point in segment.points:
                        # Извлекаем курс из расширений
                        course = None
                        if point.extensions:
                            for ext in point.extensions:
                                if hasattr(ext, 'text') and 'course' in ext.text:
                                    course = float(ext.text.split('>')[1].split('<')[0])
                        
                        track_point = GPSTrackPoint(
                            lat=point.latitude,
                            lon=point.longitude,
                            elevation=point.elevation or 0,
                            timestamp=point.time,
                            course=course
                        )
                        self.points.append(track_point)
            
            print(f"Загружено {len(self.points)} точек из GPX файла")
            
        except Exception as e:
            print(f"Ошибка при загрузке GPX файла: {e}")
            sys.exit(1)
    
    def calculate_speeds(self):
        """Вычисляет скорость между точками"""
        for i in range(1, len(self.points)):
            prev_point = self.points[i-1]
            curr_point = self.points[i]
            
            if prev_point.timestamp and curr_point.timestamp:
                # Расстояние в метрах
                distance = self.haversine_distance(
                    prev_point.lat, prev_point.lon,
                    curr_point.lat, curr_point.lon
                )
                
                # Время в часах
                time_diff = (curr_point.timestamp - prev_point.timestamp).total_seconds() / 3600
                
                if time_diff > 0:
                    curr_point.speed_kmh = distance / 1000 / time_diff
                else:
                    curr_point.speed_kmh = prev_point.speed_kmh
    
    @staticmethod
    def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """Вычисляет расстояние между двумя точками в метрах"""
        R = 6371000  # Радиус Земли в метрах
        
        lat1_rad = math.radians(lat1)
        lat2_rad = math.radians(lat2)
        delta_lat = math.radians(lat2 - lat1)
        delta_lon = math.radians(lon2 - lon1)
        
        a = (math.sin(delta_lat / 2) ** 2 + 
             math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2) ** 2)
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        
        return R * c
    
    def get_bounds(self) -> Tuple[float, float, float, float]:
        """Возвращает границы трека (min_lat, min_lon, max_lat, max_lon)"""
        lats = [p.lat for p in self.points]
        lons = [p.lon for p in self.points]
        return min(lats), min(lons), max(lats), max(lons)
    
    def get_center(self) -> Tuple[float, float]:
        """Возвращает центр трека"""
        min_lat, min_lon, max_lat, max_lon = self.get_bounds()
        return (min_lat + max_lat) / 2, (min_lon + max_lon) / 2
    
    def get_max_speed_between_points(self, start_index: int, end_index: int) -> float:
        """Возвращает максимальную скорость между двумя точками трека"""
        if start_index >= end_index or start_index < 0 or end_index >= len(self.points):
            return 0.0
        
        max_speed = 0.0
        for i in range(start_index, end_index):
            if i < len(self.points):
                max_speed = max(max_speed, self.points[i].speed_kmh)
        
        return max_speed


class WindDataLoader:
    """Класс для загрузки данных о ветре"""
    
    def __init__(self, api_key: str = None):
        self.api_key = api_key  # API ключ для погодных сервисов
        self.cache = {}  # Кэш для данных о ветре
        self.request_delay = 0.1  # Задержка между запросами
    
    def load_wind_data_for_track(self, track: GPSTrack) -> bool:
        """Загружает данные о ветре для всего трека с интерполяцией"""
        print("Загружаем данные о ветре с интерполяцией...")
        
        # Получаем точки с временными метками
        points_with_time = [p for p in track.points if p.timestamp]
        if not points_with_time:
            print("Нет точек с временными метками для загрузки данных о ветре")
            return False
        
        # Определяем 20 ключевых точек равномерно распределенных по времени
        num_key_points = min(20, len(points_with_time))
        key_indices = []
        
        if num_key_points == len(points_with_time):
            # Если точек меньше 20, используем все
            key_indices = list(range(len(points_with_time)))
        else:
            # Равномерно распределяем 20 точек
            step = len(points_with_time) / (num_key_points - 1)
            for i in range(num_key_points):
                idx = int(i * step)
                if i == num_key_points - 1:  # Последняя точка
                    idx = len(points_with_time) - 1
                key_indices.append(idx)
        
        print(f"Загружаем данные о ветре для {num_key_points} ключевых точек...")
        
        # Загружаем данные для ключевых точек
        key_wind_data = []
        for i, key_idx in enumerate(key_indices):
            point = points_with_time[key_idx]
            wind_data = self.get_wind_data_from_api(point.lat, point.lon, point.timestamp)
            key_wind_data.append((point.timestamp, wind_data))
            
            # Показываем прогресс
            progress = ((i + 1) / num_key_points) * 100
            print(f"Прогресс загрузки ключевых точек: {progress:.1f}% ({i + 1}/{num_key_points})")
        
        # Интерполируем данные для всех точек трека
        print("Интерполируем данные о ветре для всех точек...")
        
        for i, point in enumerate(track.points):
            if point.timestamp:
                # Находим ближайшие ключевые точки для интерполяции
                wind_data = self._interpolate_wind_for_point(point.timestamp, key_wind_data)
                point.wind_data = wind_data
        
        print(f"Загружены и интерполированы данные о ветре для {len(points_with_time)} точек")
        return True
    
    def _interpolate_wind_for_point(self, timestamp: datetime, key_wind_data: List[Tuple[datetime, WindData]]) -> WindData:
        """Интерполирует данные о ветре для конкретной точки времени"""
        # Находим ближайшие ключевые точки
        if len(key_wind_data) == 1:
            return key_wind_data[0][1]
        
        # Ищем позицию текущего времени между ключевыми точками
        for i in range(len(key_wind_data) - 1):
            time1, wind1 = key_wind_data[i]
            time2, wind2 = key_wind_data[i + 1]
            
            if time1 <= timestamp <= time2:
                # Вычисляем коэффициент интерполяции
                total_duration = (time2 - time1).total_seconds()
                current_duration = (timestamp - time1).total_seconds()
                ratio = current_duration / total_duration if total_duration > 0 else 0
                
                # Интерполируем данные
                return self.interpolate_wind_data(wind1, wind2, ratio)
        
        # Если время выходит за границы, возвращаем ближайшую точку
        if timestamp < key_wind_data[0][0]:
            return key_wind_data[0][1]
        else:
            return key_wind_data[-1][1]
    
    def get_wind_data_from_api(self, lat: float, lon: float, timestamp: datetime) -> Optional[WindData]:
        """Загружает данные о ветре с OpenWeatherMap API"""
        if not self.api_key:
            print("API ключ не установлен, используем синтетические данные")
            return self.get_synthetic_wind_data(lat, lon, timestamp)
        
        # Создаем ключ для кэша
        cache_key = f"{lat:.3f}_{lon:.3f}_{timestamp.strftime('%Y%m%d_%H')}"
        
        if cache_key in self.cache:
            return self.cache[cache_key]
        
        try:
            # OpenWeatherMap API
            url = "https://api.openweathermap.org/data/2.5/weather"
            params = {
                'lat': lat,
                'lon': lon,
                'appid': self.api_key,
                'units': 'metric'
            }
            
            response = requests.get(url, params=params, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                
                # Извлекаем данные о ветре
                wind_data = data.get('wind', {})
                wind_speed = wind_data.get('speed', 0)  # м/с
                wind_direction = wind_data.get('deg', 0)  # градусы
                wind_gusts = wind_data.get('gust', None)  # порывы
                
                wind_info = WindData(
                    speed=wind_speed,
                    direction=wind_direction,
                    gusts=wind_gusts,
                    timestamp=timestamp
                )
                
                # Кэшируем результат
                self.cache[cache_key] = wind_info
                
                # Задержка между запросами
                time.sleep(self.request_delay)
                
                return wind_info
            else:
                print(f"Ошибка API: {response.status_code}")
                return self.get_synthetic_wind_data(lat, lon, timestamp)
                
        except Exception as e:
            print(f"Ошибка загрузки данных о ветре: {e}")
            return self.get_synthetic_wind_data(lat, lon, timestamp)
    
    def get_synthetic_wind_data(self, lat: float, lon: float, timestamp: datetime) -> WindData:
        """Создает синтетические данные о ветре как fallback"""
        # Используем время и координаты для генерации стабильных данных
        time_factor = timestamp.timestamp() * 0.0001
        coord_factor = (lat + lon) * 0.01
        
        wind_speed = 5.0 + 2.0 * math.sin(time_factor + coord_factor)
        base_direction = 225 + 30 * math.sin(coord_factor)
        wind_direction = base_direction + 15 * math.sin(time_factor * 0.5)
        wind_gusts = wind_speed + 1.5 + 0.5 * math.sin(time_factor * 1.2)
        
        return WindData(
            speed=wind_speed,
            direction=wind_direction,
            gusts=wind_gusts,
            timestamp=timestamp
        )
    
    def interpolate_wind_data(self, wind1: WindData, wind2: WindData, ratio: float) -> WindData:
        """Интерполирует данные о ветре между двумя точками"""
        # Интерполируем скорость ветра
        speed = wind1.speed + (wind2.speed - wind1.speed) * ratio
        
        # Интерполируем направление ветра (учитываем циклический характер углов)
        direction = self._interpolate_angle(wind1.direction, wind2.direction, ratio)
        
        # Интерполируем порывы ветра
        gusts = None
        if wind1.gusts is not None and wind2.gusts is not None:
            gusts = wind1.gusts + (wind2.gusts - wind1.gusts) * ratio
        elif wind1.gusts is not None:
            gusts = wind1.gusts
        elif wind2.gusts is not None:
            gusts = wind2.gusts
        
        return WindData(
            speed=speed,
            direction=direction,
            gusts=gusts,
            timestamp=None  # Время будет установлено при использовании
        )
    
    def _interpolate_angle(self, angle1: float, angle2: float, ratio: float) -> float:
        """Интерполирует углы с учетом циклического характера (0-360°)"""
        # Нормализуем углы
        angle1 = angle1 % 360
        angle2 = angle2 % 360
        
        # Вычисляем кратчайший путь между углами
        diff = angle2 - angle1
        if diff > 180:
            diff -= 360
        elif diff < -180:
            diff += 360
        
        # Интерполируем и нормализуем результат
        result = (angle1 + diff * ratio) % 360
        return result
    
    def get_wind_data_for_point(self, lat: float, lon: float, timestamp: datetime) -> Optional[WindData]:
        """Получает данные о ветре для конкретной точки"""
        # В реальном приложении здесь был бы API вызов
        # Для демонстрации возвращаем синтетические данные
        wind_speed = 5.0 + 2.0 * math.sin(timestamp.timestamp() * 0.001)
        # Более стабильное направление ветра
        base_direction = 225  # Юго-запад как базовое направление
        wind_direction = base_direction + 15 * math.sin(timestamp.timestamp() * 0.0001)
        wind_gusts = wind_speed + 1.5
        
        return WindData(
            speed=wind_speed,
            direction=wind_direction,
            gusts=wind_gusts,
            timestamp=timestamp
        )


class MapDownloader:
    """Класс для загрузки карт"""
    
    def __init__(self, zoom_level: int = None, tile_padding: int = 2):
        self.tile_size_pixels = 256  # Размер тайла в пикселях (всегда 256x256)
        self.zoom_level = zoom_level
        self.tile_padding = tile_padding  # Запас тайлов с каждой стороны
        self.request_delay = 0.1  # Задержка между запросами в секундах
        
        # Альтернативные источники тайлов
        self.tile_sources = [
            "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
            "https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
            "https://mt1.google.com/vt/lyrs=m&x={x}&y={y}&z={z}",
            "https://tile.thunderforest.com/landscape/{z}/{x}/{y}.png?apikey=YOUR_API_KEY"
        ]
    
    def get_tile_size_meters(self, zoom: int = None) -> float:
        """Возвращает размер тайла в метрах для заданного zoom уровня"""
        if zoom is None:
            zoom = self.zoom_level
        if zoom is None:
            return 0
        
        # На zoom 0: один тайл покрывает всю Землю (40075 км по экватору)
        # На каждом следующем zoom уровне размер уменьшается в 2 раза
        earth_circumference = 40075000  # Окружность Земли в метрах
        return earth_circumference / (2 ** zoom)
    
    def get_tile_size_degrees(self, zoom: int = None, latitude: float = 0) -> Tuple[float, float]:
        """Возвращает размер тайла в градусах для заданного zoom уровня и широты"""
        if zoom is None:
            zoom = self.zoom_level
        if zoom is None:
            return 0, 0
        
        # Ширина в градусах долготы (зависит от широты)
        lon_degrees = 360.0 / (2 ** zoom)
        
        # Ширина в градусах широты (примерно одинакова везде)
        lat_degrees = 180.0 / (2 ** zoom)
        
        return lat_degrees, lon_degrees
    
    def lat_lon_to_tile_coords(self, lat: float, lon: float, zoom: int) -> Tuple[int, int]:
        """Конвертирует координаты в тайловые координаты (Web Mercator проекция)"""
        # Преобразуем в радианы
        lat_rad = math.radians(lat)
        lon_rad = math.radians(lon)
        
        # Web Mercator проекция
        n = 2.0 ** zoom
        x = int((lon_rad + math.pi) / (2 * math.pi) * n)
        y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
        
        return x, y
    
    def tile_coords_to_lat_lon(self, x: int, y: int, zoom: int) -> Tuple[float, float]:
        """Конвертирует тайловые координаты обратно в lat/lon"""
        n = 2.0 ** zoom
        lon_rad = x / n * 2.0 * math.pi - math.pi
        lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n)))
        
        return math.degrees(lat_rad), math.degrees(lon_rad)
    

    def tile_bounds(self, x: int, y: int, zoom: int) -> Tuple[float, float, float, float]:
        """
        Возвращает координаты углов тайла в формате:
        (северная_широта, западная_долгота, южная_широта, восточная_долгота)
        """
        n = 2.0 ** zoom
        
        # Западная и восточная долготы
        west_lon = x / n * 360.0 - 180.0
        east_lon = (x + 1) / n * 360.0 - 180.0
        
        # Северная и южная широты (формула Меркатора)
        north_lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
        south_lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / n))))
        
        return north_lat, west_lon, south_lat, east_lon
        
    def tile_size_degrees(self, x: int, y: int, zoom: int) -> Tuple[float, float]:
        """
        Возвращает размеры тайла в градусах:
        (высота_в_градусах, ширина_в_градусах)
        """
        north, west, south, east = self.tile_bounds(x, y, zoom)
        
        height_deg = abs(north - south)  # высота в градусах широты
        width_deg = abs(east - west)     # ширина в градусах долготы
        
        return height_deg, width_deg
    def detailed_tile_info(self, x: int, y: int, zoom: int) -> dict:
        """Полная информация о тайле"""
        
        # Координаты углов
        north, west, south, east = self.tile_bounds(x, y, zoom)
        
        # Размеры в градусах
        height_deg, width_deg = self.tile_size_degrees(x, y, zoom)
        
        # Центр тайла
        center_lat = (north + south) / 2
        center_lon = (west + east) / 2
        
        print(f"Тайл: x={x}, y={y}, zoom={zoom}")
        print(f"Северо-западный угол: {north:.6f}°N, {west:.6f}°E")
        print(f"Северо-восточный угол: {north:.6f}°N, {east:.6f}°E") 
        print(f"Юго-западный угол: {south:.6f}°N, {west:.6f}°E")
        print(f"Юго-восточный угол: {south:.6f}°N, {east:.6f}°E")
        print(f"Центр: {center_lat:.6f}°N, {center_lon:.6f}°E")
        print(f"Размер: {height_deg:.6f}° × {width_deg:.6f}°")
        print(f"Площадь: {height_deg * width_deg:.8f} квадратных градусов")
        
        return {
            'north': north,
            'south': south, 
            'west': west,
            'east': east,
            'center_lat': center_lat,
            'center_lon': center_lon,
            'height_deg': height_deg,
            'width_deg': width_deg
        }

    def download_tile(self, x: int, y: int, z: int) -> Optional[np.ndarray]:
        """Загружает один тайл с попыткой использования разных источников"""
        import time
        
        for source_url in self.tile_sources:
            try:
                # Форматируем URL для разных источников
                if "openstreetmap" in source_url:
                    url = source_url.format(z=z, x=x, y=y)
                    headers = {'User-Agent': 'GPS-Tracker-Video-Converter/1.0'}
                elif "arcgisonline" in source_url:
                    url = source_url.format(z=z, x=x, y=y)
                    headers = {'User-Agent': 'GPS-Tracker-Video-Converter/1.0'}
                elif "google" in source_url:
                    url = source_url.format(x=x, y=y, z=z)
                    headers = {'User-Agent': 'Mozilla/5.0 (compatible; GPS-Tracker/1.0)'}
                elif "thunderforest" in source_url:
                    # Пропускаем Thunderforest без API ключа
                    continue
                else:
                    url = source_url.format(z=z, x=x, y=y)
                    headers = {'User-Agent': 'GPS-Tracker-Video-Converter/1.0'}
                
                response = requests.get(url, headers=headers, timeout=15)
                
                if response.status_code == 200:
                    tile_data = np.frombuffer(response.content, np.uint8)
                    tile_image = cv2.imdecode(tile_data, cv2.IMREAD_COLOR)
                    
                    if tile_image is not None and tile_image.shape[0] == self.tile_size_pixels:
                        # Добавляем небольшую задержку между запросами
                        time.sleep(self.request_delay)
                        return tile_image
                
            except Exception as e:
                print(f"Ошибка загрузки тайла {x},{y} с {source_url}: {e}")
                continue
        
        # Если все источники не сработали, возвращаем None
        return None
    

    
    def download_map_with_bounds(self, bounds: Tuple[float, float, float, float], width: int, height: int) -> np.ndarray:
        """Загружает карту с запасом тайлов для избежания черных областей"""
        min_lat, min_lon, max_lat, max_lon = bounds
        
        # Получаем координаты тайлов для покрытия границ
        min_tile_x, min_tile_y, max_tile_x, max_tile_y = self.get_tile_grid_bounds(bounds)
        
        # Вычисляем количество тайлов для загрузки
        tiles_to_load_x = max_tile_x - min_tile_x + 1
        tiles_to_load_y = max_tile_y - min_tile_y + 1
        
        print(f"Загружаем карту {tiles_to_load_x}x{tiles_to_load_y} тайлов (zoom {self.zoom_level})...")
        print(f"Границы тайлов: ({min_tile_x}, {min_tile_y}) - ({max_tile_x}, {max_tile_y})")
        
        # Получаем точные границы загруженной карты на основе тайлов
        precise_bounds = self.get_precise_tile_bounds(min_tile_x, min_tile_y, max_tile_x, max_tile_y, self.zoom_level)
        print(f"Точные границы загруженной карты: {precise_bounds}")
        
        # Создаем массив для карты
        map_width = tiles_to_load_x * self.tile_size_pixels
        map_height = tiles_to_load_y * self.tile_size_pixels
        map_image = np.zeros((map_height, map_width, 3), dtype=np.uint8)
        
        # Загружаем тайлы
        total_tiles = tiles_to_load_x * tiles_to_load_y
        loaded_tiles = 0
        
        for i in range(tiles_to_load_y):
            for j in range(tiles_to_load_x):
                tile_x = min_tile_x + j
                tile_y = min_tile_y + i
                
                tile_image = self.download_tile(tile_x, tile_y, self.zoom_level)
                
                if tile_image is not None:
                    # Размещаем тайл на карте
                    start_y = i * self.tile_size_pixels
                    end_y = start_y + self.tile_size_pixels
                    start_x = j * self.tile_size_pixels
                    end_x = start_x + self.tile_size_pixels
                    
                    map_image[start_y:end_y, start_x:end_x] = tile_image
                    loaded_tiles += 1
                
                # Показываем прогресс
                progress = (loaded_tiles / total_tiles) * 100
                if loaded_tiles % 5 == 0:  # Каждые 5 тайлов
                    print(f"Прогресс загрузки карты: {progress:.1f}% ({loaded_tiles}/{total_tiles} тайлов)")
        
        print(f"Загружено {loaded_tiles}/{total_tiles} тайлов успешно")
        
        # Сохраняем точные границы для последующего использования
        self._precise_bounds = precise_bounds
        
        # Возвращаем карту полного размера для полного покрытия области отрисовки
        # Коэффициенты масштабирования будут учитывать реальные границы загруженной карты
        return map_image
    
    
    def get_bounds_map_bounds(self, bounds: Tuple[float, float, float, float], map_width: int, map_height: int) -> Tuple[float, float, float, float]:
        """Возвращает реальные границы загруженной карты с учетом запаса тайлов"""
        # Если у нас есть точные границы, используем их
        if hasattr(self, '_precise_bounds'):
            return self._precise_bounds
        
        min_lat, min_lon, max_lat, max_lon = bounds
        
        # Получаем тайловые координаты границ
        min_tile_x, max_tile_y = self.lat_lon_to_tile_coords(min_lat, min_lon, self.zoom_level)
        max_tile_x, min_tile_y = self.lat_lon_to_tile_coords(max_lat, max_lon, self.zoom_level)
        
        # Добавляем тот же запас тайлов, что и при загрузке
        min_tile_x -= self.tile_padding
        max_tile_x += self.tile_padding
        min_tile_y -= self.tile_padding
        max_tile_y += self.tile_padding
        
        # Реальные границы загруженной карты (включая запас тайлов)
        real_min_lat, real_min_lon = self.tile_coords_to_lat_lon(min_tile_x, max_tile_y, self.zoom_level)
        real_max_lat, real_max_lon = self.tile_coords_to_lat_lon(max_tile_x, min_tile_y, self.zoom_level)
        
        return real_min_lat, real_min_lon, real_max_lat, real_max_lon
    
    def get_precise_tile_bounds(self, min_tile_x: int, min_tile_y: int, max_tile_x: int, max_tile_y: int, zoom: int) -> Tuple[float, float, float, float]:
        """Возвращает точные границы области тайлов на основе координат угловых тайлов"""
        # Получаем границы левого верхнего тайла (min_tile_x, min_tile_y)
        top_left_north, top_left_west, _, _ = self.tile_bounds(min_tile_x, min_tile_y, zoom)
        
        # Получаем границы правого нижнего тайла (max_tile_x, max_tile_y)
        _, _, bottom_right_south, bottom_right_east = self.tile_bounds(max_tile_x, max_tile_y, zoom)
        
        return top_left_north, top_left_west, bottom_right_south, bottom_right_east
    
    def get_tile_grid_bounds(self, bounds: Tuple[float, float, float, float]) -> Tuple[int, int, int, int]:
        """Возвращает координаты тайлов для покрытия заданных границ"""
        min_lat, min_lon, max_lat, max_lon = bounds
        
        # Получаем тайловые координаты углов
        min_tile_x, max_tile_y = self.lat_lon_to_tile_coords(min_lat, min_lon, self.zoom_level)
        max_tile_x, min_tile_y = self.lat_lon_to_tile_coords(max_lat, max_lon, self.zoom_level)
        
        # Добавляем запас тайлов
        min_tile_x -= self.tile_padding
        max_tile_x += self.tile_padding
        min_tile_y -= self.tile_padding
        max_tile_y += self.tile_padding
        
        return min_tile_x, min_tile_y, max_tile_x, max_tile_y
    
    def adjust_bounds_for_aspect_ratio(self, bounds: Tuple[float, float, float, float], width: int, height: int) -> Tuple[float, float, float, float]:
        """Корректирует границы для соответствия соотношению сторон области отрисовки"""
        min_lat, min_lon, max_lat, max_lon = bounds
        
        # Вычисляем соотношения сторон
        track_lat_range = max_lat - min_lat
        track_lon_range = max_lon - min_lon
        track_aspect_ratio : float = track_lon_range / track_lat_range
        render_aspect_ratio : float = width / height

        print(f"Соотношение сторон трека: {track_aspect_ratio}")
        print(f"Соотношение сторон области отрисовки: {render_aspect_ratio}")
        
        # Корректируем границы с минимальным расширением
        if track_aspect_ratio > render_aspect_ratio:
            print(f"Трек шире области отрисовки, нужно увеличить высоту (широту)")
            adjusted_lat_range = track_lon_range / render_aspect_ratio
            lat_expansion = (adjusted_lat_range - track_lat_range) / 2 * 0.1  # Уменьшаем расширение в 10 раз
            
            adjusted_min_lat = (max_lat + min_lat)/2 - lat_expansion
            adjusted_max_lat = (max_lat + min_lat)/2 + lat_expansion
            adjusted_min_lon = min_lon
            adjusted_max_lon = max_lon
           
        else:
            print(f"Трек выше области отрисовки, нужно увеличить ширину (долготу)")
            adjusted_lon_range = track_lat_range * render_aspect_ratio
            lon_expansion = (adjusted_lon_range - track_lon_range) / 2 * 0.1  # Уменьшаем расширение в 10 раз
            
            adjusted_min_lat = min_lat
            adjusted_max_lat = max_lat
            adjusted_min_lon = min_lon - lon_expansion
            adjusted_max_lon = max_lon + lon_expansion
        print(f"Скорректированное соотношение сторон: {(adjusted_max_lon - adjusted_min_lon) / (adjusted_max_lat - adjusted_min_lat)}")
        
        return adjusted_min_lat, adjusted_min_lon, adjusted_max_lat, adjusted_max_lon
    
    def calculate_optimal_zoom(self, bounds: Tuple[float, float, float, float], target_width: int, target_height: int) -> int:
        """Вычисляет оптимальный zoom уровень на основе размера области"""
        min_lat, min_lon, max_lat, max_lon = bounds
        
        # Вычисляем размеры области
        lat_range = max_lat - min_lat
        lon_range = max_lon - min_lon
        
        # Находим максимальный диапазон
        max_range = max(lat_range, lon_range)
        
        # Вычисляем желаемый размер в метрах (примерно 90% от размера карты)
        target_size_meters = max_range * 111000 * 0.9  # Примерно 90% от размера карты
        
        print(f"Размер области: {max_range:.6f} градусов ({target_size_meters:.0f} метров)")
        
        # Вычисляем zoom уровень на основе размера тайла в метрах
        # Формула: zoom = log2(earth_circumference / tile_size_meters)
        earth_circumference = 40075000  # Окружность Земли в метрах
        zoom = int(math.log2(earth_circumference / target_size_meters))
        
        # Добавляем 1-2 уровня для лучшего масштаба
        zoom += 3
        
        # Ограничиваем zoom уровень разумными пределами
        zoom = max(14, min(18, zoom))  # Минимум zoom 14 для хорошей детализации
        
        tile_size_meters = self.get_tile_size_meters(zoom)
        print(f"Выбранный zoom: {zoom}, размер тайла: {tile_size_meters:.0f} метров")
        
        return zoom


class VideoGenerator:
    """Класс для генерации видео"""
    
    def __init__(self, width: int = 1920, height: int = 1080, fps: int = 30, show_tile_grid: bool = False, weather_api_key: str = None):
        self.width = width
        self.height = height
        self.fps = fps
        self.show_tile_grid = show_tile_grid
        self.map_downloader = MapDownloader()
        self.wind_loader = WindDataLoader(weather_api_key)
    
    def lat_lon_to_pixel(self, lat: float, lon: float, bounds: Tuple[float, float, float, float], map_width: int = None, map_height: int = None) -> Tuple[int, int]:
        """Конвертирует координаты в пиксели с учетом Web Mercator проекции"""
        min_lat, min_lon, max_lat, max_lon = bounds
        
        # Используем размер карты, если указан, иначе размер области отрисовки
        if map_width is None:
            map_width = self.width
        if map_height is None:
            map_height = self.height
        
        # Преобразуем границы в Web Mercator проекцию
        min_x_merc, min_y_merc = self._lat_lon_to_web_mercator(min_lat, min_lon)
        max_x_merc, max_y_merc = self._lat_lon_to_web_mercator(max_lat, max_lon)
        
        # Преобразуем текущую точку
        x_merc, y_merc = self._lat_lon_to_web_mercator(lat, lon)
        
        # Нормализуем координаты в Web Mercator пространстве
        x_ratio = (x_merc - min_x_merc) / (max_x_merc - min_x_merc) if (max_x_merc - min_x_merc) != 0 else 0
        y_ratio = (y_merc - min_y_merc) / (max_y_merc - min_y_merc) if (max_y_merc - min_y_merc) != 0 else 0
        
        # Преобразуем в пиксели карты
        x = int(x_ratio * map_width)
        y = int((1.0 - y_ratio) * map_height)  # Инвертируем Y координату
        
        return max(0, min(map_width - 1, x)), max(0, min(map_height - 1, y))
    
    def lat_lon_to_pixel_tile_based(self, lat: float, lon: float, bounds: Tuple[float, float, float, float], 
                                   map_width: int, map_height: int, zoom: int, 
                                   min_tile_x: int, min_tile_y: int, max_tile_x: int, max_tile_y: int) -> Tuple[int, int]:
        """Конвертирует координаты в пиксели на основе тайловых координат для точного выравнивания"""
        
        # Получаем точные границы тайлов
        top_left_north, top_left_west, _, _ = self.map_downloader.tile_bounds(min_tile_x, min_tile_y, zoom)
        _, _, bottom_right_south, bottom_right_east = self.map_downloader.tile_bounds(max_tile_x, max_tile_y, zoom)
        
        # Вычисляем размеры области в градусах на основе точных границ тайлов
        lat_range = top_left_north - bottom_right_south
        lon_range = bottom_right_east - top_left_west
        
        # Нормализуем координаты относительно точных границ тайлов
        x_ratio = (lon - top_left_west) / lon_range if lon_range != 0 else 0
        y_ratio = (top_left_north - lat) / lat_range if lat_range != 0 else 0  # Инвертируем Y
        
        # Преобразуем в пиксели карты
        x = int(x_ratio * map_width)
        y = int(y_ratio * map_height)
        
        return max(0, min(map_width - 1, x)), max(0, min(map_height - 1, y))
    
    def lat_lon_to_pixel_with_offset(self, lat: float, lon: float, bounds: Tuple[float, float, float, float], 
                                   map_width: int, map_height: int, actual_bounds: Tuple[float, float, float, float],
                                   scale_factor: float, offset_x: int, offset_y: int) -> Tuple[int, int]:
        """Конвертирует координаты в пиксели с учетом смещения карты и масштабирования"""
        # Сначала преобразуем в пиксели на полной карте
        x_map, y_map = self.lat_lon_to_pixel(lat, lon, bounds, map_width, map_height)
        
        # Затем применяем масштабирование и смещение
        x_scaled = int(x_map * scale_factor) + offset_x
        y_scaled = int(y_map * scale_factor) + offset_y
        
        return x_scaled, y_scaled
    
    
    def _lat_lon_to_web_mercator(self, lat: float, lon: float) -> Tuple[float, float]:
        """Преобразует lat/lon в Web Mercator проекцию (EPSG:3857)"""
        # Константы для Web Mercator
        R = 6378137.0  # Радиус Земли в метрах
        
        # Преобразуем в радианы
        lat_rad = math.radians(lat)
        lon_rad = math.radians(lon)
        
        # Web Mercator проекция
        x = R * lon_rad
        y = R * math.log(math.tan(math.pi / 4 + lat_rad / 2))
        
        return x, y
    
    def draw_arrow(self, image: np.ndarray, x: int, y: int, angle: float, size: int = 20, color: Tuple[int, int, int] = (255, 0, 0)):
        """Рисует стрелку на изображении"""
        # Конвертируем угол в радианы
        angle_rad = math.radians(angle)
        
        # Координаты концов стрелки
        end_x = int(x + size * math.cos(angle_rad))
        end_y = int(y + size * math.sin(angle_rad))
        
        # Рисуем основную линию стрелки
        cv2.line(image, (x, y), (end_x, end_y), color, 3)
        
        # Рисуем наконечник стрелки
        arrow_length = size * 0.3
        angle1 = angle_rad + math.pi * 0.8
        angle2 = angle_rad - math.pi * 0.8
        
        tip1_x = int(end_x + arrow_length * math.cos(angle1))
        tip1_y = int(end_y + arrow_length * math.sin(angle1))
        tip2_x = int(end_x + arrow_length * math.cos(angle2))
        tip2_y = int(end_y + arrow_length * math.sin(angle2))
        
        cv2.line(image, (end_x, end_y), (tip1_x, tip1_y), color, 3)
        cv2.line(image, (end_x, end_y), (tip2_x, tip2_y), color, 3)
        
        # Рисуем кружок в центре
        cv2.circle(image, (x, y), 5, color, -1)
    
    def draw_dashed_line(self, image: np.ndarray, pt1: Tuple[int, int], pt2: Tuple[int, int], 
                        color: Tuple[int, int, int] = (128, 128, 128), thickness: int = 1, 
                        dash_length: int = 10, gap_length: int = 5):
        """Рисует пунктирную линию между двумя точками"""
        x1, y1 = pt1
        x2, y2 = pt2
        
        # Вычисляем расстояние и направление
        dx = x2 - x1
        dy = y2 - y1
        distance = math.sqrt(dx*dx + dy*dy)
        
        if distance == 0:
            return
        
        # Нормализуем направление
        dx_norm = dx / distance
        dy_norm = dy / distance
        
        # Рисуем пунктирную линию
        current_distance = 0
        draw_dash = True
        
        while current_distance < distance:
            if draw_dash:
                # Вычисляем конец текущего штриха
                dash_end_distance = min(current_distance + dash_length, distance)
                dash_end_x = int(x1 + dash_end_distance * dx_norm)
                dash_end_y = int(y1 + dash_end_distance * dy_norm)
                
                # Рисуем штрих
                cv2.line(image, (int(x1 + current_distance * dx_norm), int(y1 + current_distance * dy_norm)), 
                        (dash_end_x, dash_end_y), color, thickness)
            
            # Переходим к следующему сегменту
            current_distance += dash_length + gap_length
            draw_dash = not draw_dash
    
    def draw_track(self, image: np.ndarray, track: GPSTrack, current_index: int, bounds: Tuple[float, float, float, float], map_width: int = None, map_height: int = None):
        """Рисует трек на изображении"""
        if current_index < 2:
            return
        
        # Рисуем пройденную часть трека
        for i in range(current_index):
            x1, y1 = self.lat_lon_to_pixel(track.points[i].lat, track.points[i].lon, bounds, map_width, map_height)
            x2, y2 = self.lat_lon_to_pixel(track.points[i+1].lat, track.points[i+1].lon, bounds, map_width, map_height)
            cv2.line(image, (x1, y1), (x2, y2), (0, 255, 0), 3)
    
    def draw_track_with_offset(self, image: np.ndarray, track: GPSTrack, current_index: int, bounds: Tuple[float, float, float, float], map_width: int, map_height: int, offset_x: int, offset_y: int):
        """Рисует трек на изображении с учетом смещения"""
        if current_index < 2:
            return
        
        # Рисуем пройденную часть трека с учетом смещения
        for i in range(current_index):
            x1, y1 = self.lat_lon_to_pixel(track.points[i].lat, track.points[i].lon, bounds, map_width, map_height)
            x2, y2 = self.lat_lon_to_pixel(track.points[i+1].lat, track.points[i+1].lon, bounds, map_width, map_height)
            
            # Добавляем смещение
            x1 += offset_x
            y1 += offset_y
            x2 += offset_x
            y2 += offset_y
            
            cv2.line(image, (x1, y1), (x2, y2), (0, 255, 0), 3)
    
    def draw_track_with_correction(self, image: np.ndarray, track: GPSTrack, current_index: int, bounds: Tuple[float, float, float, float], map_width: int, map_height: int, correction_x: int, correction_y: int):
        """Рисует трек на изображении с корректирующим смещением"""
        if current_index < 2:
            return
        
        # Рисуем пройденную часть трека с корректирующим смещением
        for i in range(current_index):
            x1, y1 = self.lat_lon_to_pixel(track.points[i].lat, track.points[i].lon, bounds, map_width, map_height)
            x2, y2 = self.lat_lon_to_pixel(track.points[i+1].lat, track.points[i+1].lon, bounds, map_width, map_height)
            
            # Добавляем корректирующее смещение
            x1 += correction_x
            y1 += correction_y
            x2 += correction_x
            y2 += correction_y
            
            cv2.line(image, (x1, y1), (x2, y2), (0, 255, 0), 3)
    
    def draw_track_tile_based(self, image: np.ndarray, track: GPSTrack, current_index: int, bounds: Tuple[float, float, float, float], 
                            map_width: int, map_height: int, zoom: int, min_tile_x: int, min_tile_y: int, max_tile_x: int, max_tile_y: int):
        """Рисует трек на изображении с использованием тайловых координат для точного выравнивания"""
        if current_index < 2:
            return
        
        # Рисуем пройденную часть трека с использованием тайловых координат
        for i in range(current_index):
            x1, y1 = self.lat_lon_to_pixel_tile_based(track.points[i].lat, track.points[i].lon, bounds, map_width, map_height, zoom, min_tile_x, min_tile_y, max_tile_x, max_tile_y)
            x2, y2 = self.lat_lon_to_pixel_tile_based(track.points[i+1].lat, track.points[i+1].lon, bounds, map_width, map_height, zoom, min_tile_x, min_tile_y, max_tile_x, max_tile_y)
            
            cv2.line(image, (x1, y1), (x2, y2), (0, 255, 0), 3)
            
            # Рисуем стрелочку направления движения каждые 5 точек
            if i % 5 == 0 and i > 0:
                # Вычисляем направление движения
                if i < len(track.points) - 1:
                    # Используем курс из GPS данных, если доступен
                    course = track.points[i].course
                    if course is None:
                        # Вычисляем направление по координатам
                        dx = x2 - x1
                        dy = y2 - y1
                        if dx != 0 or dy != 0:
                            course = math.degrees(math.atan2(dy, dx))
                    
                    if course is not None:
                        # Рисуем стрелочку в середине сегмента
                        mid_x = (x1 + x2) // 2
                        mid_y = (y1 + y2) // 2
                        self.draw_arrow(image, mid_x, mid_y, course, size=15, color=(0, 255, 0))
    
    def draw_tile_grid(self, image: np.ndarray, bounds: Tuple[float, float, float, float], 
                       map_width: int, map_height: int, zoom: int, 
                       min_tile_x: int, min_tile_y: int, max_tile_x: int, max_tile_y: int,
                       color: Tuple[int, int, int] = (255, 255, 0), thickness: int = 3):
        """Рисует сетку по границам тайлов пунктиром"""
        # Вычисляем количество тайлов
        tiles_x = max_tile_x - min_tile_x + 1
        tiles_y = max_tile_y - min_tile_y + 1
        
        # Размер одного тайла в пикселях
        tile_width = map_width // tiles_x
        tile_height = map_height // tiles_y
        
        print(f"Рисуем сетку тайлов: {tiles_x}x{tiles_y}, размер тайла: {tile_width}x{tile_height}")
        
        # Рисуем вертикальные линии (границы тайлов по X)
        for i in range(tiles_x + 1):
            x = i * tile_width
            if x < map_width:
                # Рисуем пунктирную линию от верха до низа
                self.draw_dashed_line(image, (x, 0), (x, map_height - 1), color, thickness, dash_length=15, gap_length=8)
        
        # Рисуем горизонтальные линии (границы тайлов по Y)
        for i in range(tiles_y + 1):
            y = i * tile_height
            if y < map_height:
                # Рисуем пунктирную линию от левого края до правого
                self.draw_dashed_line(image, (0, y), (map_width - 1, y), color, thickness, dash_length=15, gap_length=8)
        
        # Рисуем координаты тайлов в углах
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.4
        text_color = (255, 255, 255)  # Белый цвет для текста
        text_thickness = 1
        
        # Рисуем координаты в левом верхнем углу каждого тайла
        for i in range(tiles_y):
            for j in range(tiles_x):
                tile_x = min_tile_x + j
                tile_y = min_tile_y + i
                
                # Позиция текста (левый верхний угол тайла)
                text_x = j * tile_width + 2
                text_y = i * tile_height + 12
                
                # Текст с координатами тайла
                text = f"({tile_x},{tile_y})"
                
                # Рисуем фон для текста
                (text_width, text_height), baseline = cv2.getTextSize(text, font, font_scale, text_thickness)
                cv2.rectangle(image, (text_x - 1, text_y - text_height - 1), 
                            (text_x + text_width + 1, text_y + baseline + 1), (0, 0, 0), -1)
                
                # Рисуем текст
                cv2.putText(image, text, (text_x, text_y), font, font_scale, text_color, text_thickness)
    
    def draw_speed_text(self, image: np.ndarray, x: int, y: int, speed: float):
        """Рисует текст скорости"""
        try:
            # Пробуем использовать PIL для лучшей поддержки Unicode
            self._draw_speed_text_pil(image, x, y, speed)
        except Exception as e:
            # Fallback к OpenCV
            print(f"Ошибка PIL, используем OpenCV: {e}")
            self._draw_speed_text_opencv(image, x, y, speed)
    
    def _draw_speed_text_pil(self, image: np.ndarray, x: int, y: int, speed: float):
        """Рисует текст скорости с помощью PIL"""
        # Конвертируем BGR в RGB для PIL
        pil_image = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(pil_image)
        
        # Пытаемся загрузить системный шрифт
        try:
            # Для macOS
            font_paths = [
                "/System/Library/Fonts/Arial.ttf",
                "/System/Library/Fonts/Helvetica.ttc",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/TTF/arial.ttf"
            ]
            
            font_size = 20
            font = None
            
            for font_path in font_paths:
                if os.path.exists(font_path):
                    try:
                        font = ImageFont.truetype(font_path, font_size)
                        break
                    except:
                        continue
            
            if font is None:
                # Используем стандартный шрифт
                font = ImageFont.load_default()
                
        except Exception:
            font = ImageFont.load_default()
        
        # Текст максимальной скорости за период
        speed_text = f"Max: {speed:.1f} km/h"
        
        # Получаем размер текста
        bbox = draw.textbbox((0, 0), speed_text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        
        # Рисуем фон
        padding = 5
        draw.rectangle([
            x - padding, y - text_height - padding,
            x + text_width + padding, y + padding
        ], fill=(0, 0, 0, 200))
        
        # Рисуем текст
        draw.text((x, y - text_height), speed_text, fill=(255, 255, 255), font=font)
        
        # Конвертируем обратно в BGR для OpenCV
        image[:] = cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)
    
    def _draw_speed_text_opencv(self, image: np.ndarray, x: int, y: int, speed: float):
        """Рисует текст скорости с помощью OpenCV (fallback)"""
        # Используем простой текст без кириллицы для лучшей совместимости
        speed_text = f"Max: {speed:.1f} km/h"
        
        # Создаем изображение с текстом
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.7
        thickness = 2
        color = (255, 255, 255)  # Белый цвет
        
        # Получаем размер текста
        (text_width, text_height), baseline = cv2.getTextSize(speed_text, font, font_scale, thickness)
        
        # Рисуем фон для текста (черный с прозрачностью)
        cv2.rectangle(image, (x - 8, y - text_height - 8), (x + text_width + 8, y + 8), (0, 0, 0), -1)
        
        # Рисуем текст
        cv2.putText(image, speed_text, (x, y), font, font_scale, color, thickness)
    
    def draw_wind_arrow(self, image: np.ndarray, wind_data: WindData, x: int, y: int, size: int = 30):
        """Рисует стрелку ветра как компас"""
        if wind_data is None:
            return
        
        # Направление ветра (откуда дует ветер)
        # В метеорологии направление ветра указывает, откуда дует ветер
        # Для стрелки нужно показать направление, куда дует ветер
        # Если ветер дует с севера (0°), то стрелка должна указывать на юг (180°)
        # Также нужно учесть разницу в системах координат:
        # - Метеорология: 0°=север, 90°=восток, 180°=юг, 270°=запад
        # - OpenCV: 0°=восток, 90°=юг, 180°=запад, 270°=север
        # Конвертируем: метео_угол -> OpenCV_угол
        wind_direction = (wind_data.direction + 180 - 90) % 360
        
        # Рисуем стрелку ветра (направление, куда дует ветер)
        self.draw_arrow(image, x, y, wind_direction, size=size, color=(0, 255, 255))  # Желтый цвет для ветра
        
        # Добавляем подписи направлений компаса
        self.draw_compass_labels(image, x, y, size)
    
    def draw_compass_labels(self, image: np.ndarray, center_x: int, center_y: int, size: int):
        """Рисует подписи направлений компаса"""
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.5
        thickness = 1
        color = (255, 255, 255)  # Белый цвет
        
        # Радиус для подписей
        label_radius = size + 20
        
        # Направления компаса (север, восток, юг, запад)
        directions = [
            (0, "N"),      # Север
            (90, "E"),     # Восток  
            (180, "S"),    # Юг
            (270, "W")     # Запад
        ]
        
        for angle, label in directions:
            # Вычисляем позицию для подписи
            angle_rad = math.radians(angle)
            label_x = int(center_x + label_radius * math.cos(angle_rad))
            label_y = int(center_y + label_radius * math.sin(angle_rad))
            
            # Получаем размер текста для центрирования
            (text_width, text_height), baseline = cv2.getTextSize(label, font, font_scale, thickness)
            
            # Рисуем фон для подписи
            cv2.rectangle(image, 
                         (label_x - text_width//2 - 2, label_y - text_height//2 - 2),
                         (label_x + text_width//2 + 2, label_y + text_height//2 + 2),
                         (0, 0, 0), -1)
            
            # Рисуем подпись
            cv2.putText(image, label, 
                       (label_x - text_width//2, label_y + text_height//2), 
                       font, font_scale, color, thickness)
    
    def draw_wind_text(self, image: np.ndarray, wind_data: WindData, x: int, y: int):
        """Рисует текст с информацией о ветре"""
        if wind_data is None:
            return
        
        try:
            # Пробуем использовать PIL для лучшей поддержки Unicode
            self._draw_wind_text_pil(image, x, y, wind_data)
        except Exception as e:
            # Fallback к OpenCV
            print(f"Ошибка PIL для ветра, используем OpenCV: {e}")
            self._draw_wind_text_opencv(image, x, y, wind_data)
    
    def _draw_wind_text_pil(self, image: np.ndarray, x: int, y: int, wind_data: WindData):
        """Рисует текст о ветре с помощью PIL"""
        # Конвертируем BGR в RGB для PIL
        pil_image = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(pil_image)
        
        # Пытаемся загрузить системный шрифт
        try:
            font_paths = [
                "/System/Library/Fonts/Arial.ttf",
                "/System/Library/Fonts/Helvetica.ttc",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/TTF/arial.ttf"
            ]
            
            font_size = 16
            font = None
            
            for font_path in font_paths:
                if os.path.exists(font_path):
                    try:
                        font = ImageFont.truetype(font_path, font_size)
                        break
                    except:
                        continue
            
            if font is None:
                font = ImageFont.load_default()
                
        except Exception:
            font = ImageFont.load_default()
        
        # Текст о ветре
        wind_text = f"Wind: {wind_data.speed:.1f} m/s"
        if wind_data.gusts:
            wind_text += f" (gusts: {wind_data.gusts:.1f} m/s)"
        
        # Получаем размер текста
        bbox = draw.textbbox((0, 0), wind_text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        
        # Рисуем фон
        padding = 5
        draw.rectangle([
            x - padding, y - text_height - padding,
            x + text_width + padding, y + padding
        ], fill=(0, 0, 0, 200))
        
        # Рисуем текст
        draw.text((x, y - text_height), wind_text, fill=(255, 255, 255), font=font)
        
        # Конвертируем обратно в BGR для OpenCV
        image[:] = cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)
    
    def _draw_wind_text_opencv(self, image: np.ndarray, x: int, y: int, wind_data: WindData):
        """Рисует текст о ветре с помощью OpenCV (fallback)"""
        # Текст о ветре
        wind_text = f"Wind: {wind_data.speed:.1f} m/s"
        if wind_data.gusts:
            wind_text += f" (gusts: {wind_data.gusts:.1f} m/s)"
        
        # Создаем изображение с текстом
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.6
        thickness = 2
        color = (255, 255, 255)  # Белый цвет
        
        # Получаем размер текста
        (text_width, text_height), baseline = cv2.getTextSize(wind_text, font, font_scale, thickness)
        
        # Рисуем фон для текста
        cv2.rectangle(image, (x - 8, y - text_height - 8), (x + text_width + 8, y + 8), (0, 0, 0), -1)
        
        # Рисуем текст
        cv2.putText(image, wind_text, (x, y), font, font_scale, color, thickness)
    
    def generate_video(self, track: GPSTrack, output_file: str, speed_multiplier: float = 1.0):
        """Генерирует видео из GPS трека"""
        print("Генерируем видео...")
        
        # Получаем границы трека
        bounds = track.get_bounds()
        min_lat, min_lon, max_lat, max_lon = bounds
        center_lat, center_lon = track.get_center()
        
        print(f"Центр карты: {center_lat:.6f}, {center_lon:.6f}")
        print(f"Границы: {bounds}")
        
        # Вычисляем размер области трека
        lat_range = max_lat - min_lat
        lon_range = max_lon - min_lon
        
        # Добавляем отступы вокруг трека (2% с каждой стороны для более крупного масштаба)
        padding_lat = 0 # lat_range * 0.01   
        padding_lon = 0 #lon_range * 0.01
        
        # Расширяем границы
        extended_min_lat = min_lat - padding_lat
        extended_max_lat = max_lat + padding_lat
        extended_min_lon = min_lon - padding_lon
        extended_max_lon = max_lon + padding_lon
        
        # Новый центр расширенной области
        extended_center_lat = (extended_min_lat + extended_max_lat) / 2
        extended_center_lon = (extended_min_lon + extended_max_lon) / 2
        
        print(f"Расширенные границы: ({extended_min_lat:.6f}, {extended_min_lon:.6f}, {extended_max_lat:.6f}, {extended_max_lon:.6f})")
        print(f"Новый центр: {extended_center_lat:.6f}, {extended_center_lon:.6f}")

        
        # Вычисляем оптимальный zoom уровень
        extended_bounds = (extended_min_lat, extended_min_lon, extended_max_lat, extended_max_lon)
        optimal_zoom = self.map_downloader.calculate_optimal_zoom(extended_bounds, self.width, self.height)
        
        # Обновляем zoom уровень
        self.map_downloader.zoom_level = optimal_zoom
        print(f"Оптимальный zoom уровень: {optimal_zoom}")
        
        # Корректируем границы для правильного соотношения сторон
        extended_bounds = (extended_min_lat, extended_min_lon, extended_max_lat, extended_max_lon)
        adjusted_bounds = self.map_downloader.adjust_bounds_for_aspect_ratio(extended_bounds, self.width, self.height)
        
        print(f"Исходные расширенные границы: {extended_bounds}")
        print(f"Скорректированные границы: {adjusted_bounds}")
        print(f"Скорректированное соотношение сторон: {(adjusted_bounds[2] - adjusted_bounds[0]) / (adjusted_bounds[3] - adjusted_bounds[1])}")
        
        # Загружаем карту точно в скорректированных границах
        print("Загружаем карту...")
        map_image = self.map_downloader.download_map_with_bounds(adjusted_bounds, self.width, self.height)
        
        if map_image is None or map_image.size == 0:
            print("Ошибка: не удалось загрузить карту")
            return
        
        # Получаем размер загруженной карты
        map_height, map_width = map_image.shape[:2]
        print(f"Размер загруженной карты: {map_width}x{map_height}")
        
        # Получаем реальные границы загруженной карты
        actual_bounds = self.map_downloader.get_bounds_map_bounds(adjusted_bounds, map_width, map_height)
        print(f"Границы загруженной карты: {actual_bounds}")
        
        # Используем реальные границы загруженной карты для преобразования координат
        # Это обеспечивает точное соответствие между границами трека и карты
        bounds = actual_bounds
        print(f"Используем реальные границы загруженной карты для преобразования: {bounds}")
        print(f"Скорректированные границы (adjusted_bounds): {adjusted_bounds}")
        
        # Проверяем соответствие границ тайлов
        print(f"Проверка соответствия границ:")
        print(f"  Левый верхний угол карты: {bounds[0]:.6f}, {bounds[1]:.6f}")
        print(f"  Правый нижний угол карты: {bounds[2]:.6f}, {bounds[3]:.6f}")
        
        # Получаем координаты тайлов для проверки
        min_tile_x, min_tile_y, max_tile_x, max_tile_y = self.map_downloader.get_tile_grid_bounds(adjusted_bounds)
        print(f"  Координаты тайлов: ({min_tile_x}, {min_tile_y}) - ({max_tile_x}, {max_tile_y})")
        
        # Проверяем границы угловых тайлов
        top_left_bounds = self.map_downloader.tile_bounds(min_tile_x, min_tile_y, self.map_downloader.zoom_level)
        bottom_right_bounds = self.map_downloader.tile_bounds(max_tile_x, max_tile_y, self.map_downloader.zoom_level)
        print(f"  Левый верхний тайл: {top_left_bounds}")
        print(f"  Правый нижний тайл: {bottom_right_bounds}")
        
        # Вычисляем соотношения сторон для корректного масштабирования
        map_aspect_ratio = map_width / map_height
        render_aspect_ratio = self.width / self.height
        print(f"Соотношение сторон карты: {map_aspect_ratio:.3f}")
        print(f"Соотношение сторон области отрисовки: {render_aspect_ratio:.3f}")
        
        # Определяем, как карта будет масштабироваться
        if map_aspect_ratio > render_aspect_ratio:
            # Карта шире области отрисовки - масштабируем по ширине
            scale_factor = self.width / map_width
            offset_x = 0
            offset_y = int((self.height - map_height * scale_factor) // 2)
        else:
            # Карта выше области отрисовки - масштабируем по высоте
            scale_factor = self.height / map_height
            offset_x = int((self.width - map_width * scale_factor) // 2)
            offset_y = 0
        
        print(f"Масштабирование: {scale_factor:.3f}, смещение: ({offset_x}, {offset_y})")
        
        # Вычисляем корректирующее смещение для компенсации несоответствия границ
        # Погрешность = размер тайла / соотношение сторон отрисовки
        tile_correction_x = 0 #-int(self.map_downloader.tile_size_pixels / render_aspect_ratio)
        tile_correction_y = 0 #-int(self.map_downloader.tile_size_pixels / render_aspect_ratio)
        
        print(f"Корректирующее смещение тайлов: ({tile_correction_x}, {tile_correction_y}) пикселей")
        
        # Создаем видео writer
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out = cv2.VideoWriter(output_file, fourcc, self.fps, (self.width, self.height))
        
        if not out.isOpened():
            print("Ошибка: не удалось создать видео файл")
            return
        
        # Вычисляем общую длительность
        if track.points[0].timestamp and track.points[-1].timestamp:
            total_duration = track.points[-1].timestamp - track.points[0].timestamp
            video_duration = total_duration / speed_multiplier
            total_frames = int(video_duration.total_seconds() * self.fps)
        else:
            total_frames = len(track.points) * 2  # Fallback
        
        print(f"Генерируем {total_frames} кадров...")
        
        for frame_idx in range(total_frames):
            # Вычисляем текущий индекс точки
            progress = frame_idx / total_frames
            current_index = int(progress * (len(track.points) - 1))
            
            if current_index >= len(track.points):
                current_index = len(track.points) - 1
            
            current_point = track.points[current_index]
            
            # Вычисляем максимальную скорость между предыдущим и текущим кадром
            if frame_idx > 0:
                prev_progress = (frame_idx - 1) / total_frames
                prev_index = int(prev_progress * (len(track.points) - 1))
                if prev_index >= len(track.points):
                    prev_index = len(track.points) - 1
                
                # Максимальная скорость между кадрами
                max_speed_between_frames = track.get_max_speed_between_points(prev_index, current_index + 1)
            else:
                max_speed_between_frames = current_point.speed_kmh
            
            # Создаем копию полной карты
            frame_map = map_image.copy()
            
            # Рисуем трек на полной карте с использованием тайловых координат
            self.draw_track_tile_based(frame_map, track, current_index, bounds, map_width, map_height, self.map_downloader.zoom_level, min_tile_x, min_tile_y, max_tile_x, max_tile_y)
            
            # Рисуем сетку тайлов пунктиром (если включено)
            if self.show_tile_grid:
                self.draw_tile_grid(frame_map, bounds, map_width, map_height, self.map_downloader.zoom_level, 
                                   min_tile_x, min_tile_y, max_tile_x, max_tile_y)
            
            # Рисуем стрелку на полной карте с использованием тайловых координат
            x, y = self.lat_lon_to_pixel_tile_based(current_point.lat, current_point.lon, bounds, map_width, map_height, self.map_downloader.zoom_level, min_tile_x, min_tile_y, max_tile_x, max_tile_y)
            
            # Вычисляем направление от предыдущей точки к текущей
            if current_index > 0:
                prev_point = track.points[current_index - 1]
                prev_x, prev_y = self.lat_lon_to_pixel_tile_based(prev_point.lat, prev_point.lon, bounds, map_width, map_height, self.map_downloader.zoom_level, min_tile_x, min_tile_y, max_tile_x, max_tile_y)
                
                # Вычисляем угол направления от предыдущей точки к текущей
                dx = x - prev_x
                dy = y - prev_y
                if dx != 0 or dy != 0:
                    angle = math.degrees(math.atan2(dy, dx))
                else:
                    angle = current_point.course if current_point.course is not None else 0
            else:
                angle = current_point.course if current_point.course is not None else 0
            
            # Рисуем стрелку увеличенного размера
            self.draw_arrow(frame_map, x, y, angle, size=60)
            
            # Масштабируем карту с сохранением пропорций
            if map_aspect_ratio > render_aspect_ratio:
                # Масштабируем по ширине
                new_width = self.width
                new_height = int(map_height * scale_factor)
                scaled_map = cv2.resize(frame_map, (new_width, new_height))
                
                # Создаем кадр нужного размера с черным фоном
                frame = np.zeros((self.height, self.width, 3), dtype=np.uint8)
                
                # Размещаем масштабированную карту по центру
                start_y = offset_y
                end_y = start_y + new_height
                frame[start_y:end_y, 0:new_width] = scaled_map
                
                # Позиция текста на масштабированной карте
                text_x = int(x * scale_factor) + 30
                text_y = int(y * scale_factor) + offset_y - 30
                
            else:
                # Масштабируем по высоте
                new_width = int(map_width * scale_factor)
                new_height = self.height
                scaled_map = cv2.resize(frame_map, (new_width, new_height))
                
                # Создаем кадр нужного размера с черным фоном
                frame = np.zeros((self.height, self.width, 3), dtype=np.uint8)
                
                # Размещаем масштабированную карту по центру
                start_x = offset_x
                end_x = start_x + new_width
                frame[0:new_height, start_x:end_x] = scaled_map
                
                # Позиция текста на масштабированной карте
                text_x = int(x * scale_factor) + offset_x + 30
                text_y = int(y * scale_factor) - 30
            
            # Рисуем максимальную скорость между кадрами
            self.draw_speed_text(frame, text_x, text_y, max_speed_between_frames)
            
            # Рисуем информацию о ветре в правом верхнем углу
            if current_point.wind_data:
                wind_arrow_x = self.width - 120  # Смещено левее
                wind_arrow_y = 120  # Смещено ниже
                wind_text_x = self.width - 240
                wind_text_y = 160
                
                # Рисуем стрелку ветра
                self.draw_wind_arrow(frame, current_point.wind_data, wind_arrow_x, wind_arrow_y, size=40)
                
                # Рисуем текст о ветре
                self.draw_wind_text(frame, current_point.wind_data, wind_text_x, wind_text_y)
            
            # Записываем кадр
            out.write(frame)
            
            # Показываем прогресс
            if frame_idx % (total_frames // 10) == 0:
                progress_percent = (frame_idx / total_frames) * 100
                print(f"Прогресс: {progress_percent:.1f}%")
        
        # Освобождаем ресурсы
        out.release()
        print(f"Видео сохранено: {output_file}")


def main():
    """Основная функция программы"""
    parser = argparse.ArgumentParser(description='GPS Tracker Video Converter')
    parser.add_argument('input_file', help='Путь к GPX файлу')
    parser.add_argument('speed', type=float, help='Коэффициент ускорения времени')
    parser.add_argument('--output', '-o', help='Имя выходного файла (по умолчанию: input_file_video.mp4)')
    parser.add_argument('--width', type=int, default=1920, help='Ширина видео (по умолчанию: 1920)')
    parser.add_argument('--height', type=int, default=1080, help='Высота видео (по умолчанию: 1080)')
    parser.add_argument('--fps', type=int, default=30, help='FPS видео (по умолчанию: 30)')
    parser.add_argument('--show-tile-grid', action='store_true', help='Показать сетку тайлов пунктиром')
    parser.add_argument('--weather-api-key', help='API ключ для OpenWeatherMap (для реальных данных о ветре)')
    
    args = parser.parse_args()
    
    # Проверяем существование входного файла
    if not os.path.exists(args.input_file):
        print(f"Ошибка: файл {args.input_file} не найден")
        sys.exit(1)
    
    # Определяем имя выходного файла
    if args.output:
        output_file = args.output
    else:
        base_name = os.path.splitext(os.path.basename(args.input_file))[0]
        output_file = f"{base_name}_video.mp4"
    
    print(f"Входной файл: {args.input_file}")
    print(f"Выходной файл: {output_file}")
    print(f"Коэффициент скорости: {args.speed}x")
    print(f"Разрешение: {args.width}x{args.height}")
    print(f"FPS: {args.fps}")
    
    try:
        # Загружаем GPS трек
        print("Загружаем GPS трек...")
        track = GPSTrack(args.input_file)
        
        if len(track.points) < 2:
            print("Ошибка: недостаточно точек в треке")
            sys.exit(1)
        
        # Создаем генератор видео
        video_gen = VideoGenerator(args.width, args.height, args.fps, args.show_tile_grid, args.weather_api_key)
        
        # Загружаем данные о ветре
        video_gen.wind_loader.load_wind_data_for_track(track)
        
        # Генерируем видео
        video_gen.generate_video(track, output_file, args.speed)
        
        print("Готово!")
        
    except KeyboardInterrupt:
        print("\nПрервано пользователем")
        sys.exit(1)
    except Exception as e:
        print(f"Ошибка: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()

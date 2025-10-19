# GPS Tracker Video Converter

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![Python](https://img.shields.io/badge/Python-3.7+-blue.svg)](https://python.org)
[![OpenCV](https://img.shields.io/badge/OpenCV-4.8+-green.svg)](https://opencv.org)

A powerful Python utility for converting GPS tracks into animated MP4 videos with map overlays, speed indicators, and wind data visualization.

## 🚀 Features

- **GPS Track Visualization**: Convert GPX files into animated videos
- **Interactive Maps**: Multiple tile sources with automatic fallback
- **Real-time Data**: Speed indicators and wind data visualization
- **High Quality**: 1920x1080 output with customizable parameters
- **Cross-platform**: Works on Windows, macOS, and Linux
- **Weather Integration**: Optional OpenWeatherMap API integration

## 📋 Table of Contents

- [Installation](#installation)
- [Quick Start](#quick-start)
- [Usage](#usage)
- [Configuration](#configuration)
- [API Reference](#api-reference)
- [Contributing](#contributing)
- [License](#license)

## 🛠 Installation

### Prerequisites

- Python 3.7 or higher
- Internet connection for map tile downloads

### Install Dependencies

```bash
pip install -r requirements.txt
```

### Quick Setup

Use the provided setup script:

```bash
chmod +x run.sh
./run.sh input_file.gpx 2.0
```

## 🚀 Quick Start

### Basic Usage

```bash
python gps_converter.py input_file.gpx speed_multiplier
```

### Examples

```bash
# Create video with normal speed
python gps_converter.py track.gpx 1.0

# Create video with 2x speed
python gps_converter.py track.gpx 2.0

# Create video with custom resolution
python gps_converter.py track.gpx 2.0 --width 1280 --height 720 --fps 15

# Show tile grid for debugging
python gps_converter.py track.gpx 2.0 --show-tile-grid

# Use weather API for real wind data
python gps_converter.py track.gpx 2.0 --weather-api-key YOUR_API_KEY
```

## 📖 Usage

### Command Line Arguments

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `input_file` | str | Required | Path to GPX file |
| `speed` | float | Required | Time acceleration multiplier |
| `--output`, `-o` | str | Auto-generated | Output video filename |
| `--width` | int | 1920 | Video width in pixels |
| `--height` | int | 1080 | Video height in pixels |
| `--fps` | int | 30 | Video frames per second |
| `--show-tile-grid` | flag | False | Show tile grid overlay |
| `--weather-api-key` | str | None | OpenWeatherMap API key |

### Supported Input Formats

- **GPX 1.1**: Compatible with Locus Map, Garmin, and other GPS applications
- **Extensions**: Supports course data and custom extensions

### Output Format

- **MP4**: H.264 encoded video
- **Resolution**: Customizable (default: 1920x1080)
- **Frame Rate**: 15-60 FPS (default: 30)

## ⚙️ Configuration

### Map Tile Sources

The application automatically switches between multiple tile sources:

1. **OpenStreetMap** (primary)
2. **ArcGIS World Imagery** (satellite)
3. **Google Maps** (satellite/terrain)
4. **Thunderforest** (with API key)

### Weather Data Integration

For real weather data, obtain a free API key from [OpenWeatherMap](https://openweathermap.org/api):

```bash
python gps_converter.py track.gpx 2.0 --weather-api-key YOUR_API_KEY
```

Without an API key, the application uses synthetic wind data for demonstration.

## 🔧 Technical Details

### Architecture

The application consists of several key components:

- **GPSTrack**: GPS data parsing and processing
- **MapDownloader**: Tile downloading and map assembly
- **WindDataLoader**: Weather data integration
- **VideoGenerator**: Video creation and rendering

### Coordinate Systems

- **Input**: WGS84 (GPS coordinates)
- **Processing**: Web Mercator (EPSG:3857)
- **Output**: Pixel coordinates with proper scaling

### Performance Optimizations

- Automatic zoom level calculation
- Tile caching and reuse
- Efficient coordinate transformations
- Memory-optimized video generation

## 📚 API Reference

### Core Classes

#### `GPSTrack`
```python
track = GPSTrack(gpx_file)
bounds = track.get_bounds()
center = track.get_center()
```

#### `MapDownloader`
```python
downloader = MapDownloader(zoom_level=16)
map_image = downloader.download_map_with_bounds(bounds, width, height)
```

#### `VideoGenerator`
```python
generator = VideoGenerator(width=1920, height=1080, fps=30)
generator.generate_video(track, output_file, speed_multiplier)
```

### Key Methods

- `lat_lon_to_pixel()`: Coordinate transformation
- `draw_track()`: Track visualization
- `draw_arrow()`: Direction indicators
- `draw_speed_text()`: Speed display

## 🤝 Contributing

We welcome contributions! Please see our [Contributing Guidelines](CONTRIBUTING.md) for details.

### Development Setup

1. Fork the repository
2. Create a feature branch
3. Install development dependencies:
   ```bash
   pip install -r requirements-dev.txt
   ```
4. Make your changes
5. Run tests: `python -m pytest`
6. Submit a pull request

### Reporting Issues

Please use the [GitHub Issues](https://github.com/yourusername/gps-tracker-video-converter/issues) page to report bugs or request features.

## 📄 License

This project is licensed under the Apache License 2.0 - see the [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

- [OpenStreetMap](https://www.openstreetmap.org/) for map tiles
- [OpenWeatherMap](https://openweathermap.org/) for weather data
- [GPXpy](https://github.com/tkrajina/gpxpy) for GPX parsing
- [OpenCV](https://opencv.org/) for video processing



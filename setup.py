import os
from glob import glob
from setuptools import find_packages, setup

package_name = 'machine_temperature_monitor'

setup(
    name=package_name,
    version='1.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
         ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'),
         glob('launch/*.launch.py')),
        (os.path.join('share', package_name, 'config'),
         glob('config/*.yaml')),
        (os.path.join('share', package_name, 'dashboard'),
         glob('dashboard/*.py')),
        (os.path.join('share', package_name, 'ml', 'models'),
         glob('ml/models/*')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Aryanandha',
    maintainer_email='aryanandha633@gmail.com',
    description='ROS 2 machine temperature monitoring with hysteresis, diagnostics, and digital twin simulation',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'temperature_sensor = machine_temperature_monitor.temperature_sensor:main',
            'temperature_monitor = machine_temperature_monitor.temperature_monitor:main',
            'esp32_serial_bridge = machine_temperature_monitor.esp32_serial_bridge:main',
            'vibration_monitor = machine_temperature_monitor.vibration_monitor:main',
            'ml_prediction_node = machine_temperature_monitor.ml_prediction_node:main',
            'ml_data_collector = machine_temperature_monitor.data_collector_node:main',
            'actuator_controller = machine_temperature_monitor.actuator_controller:main',
            'dashboard_bridge = machine_temperature_monitor.dashboard_bridge:main',
            'evidence_logger = machine_temperature_monitor.evidence_logger:main',
            'machine_dashboard = machine_temperature_monitor.machine_dashboard:main',
            'rviz_marker_publisher = machine_temperature_monitor.rviz_marker_publisher:main',
            'test_sequence = machine_temperature_monitor.test_sequence:main',
            'full_system_test = machine_temperature_monitor.full_system_test:main',
        ],
    },
)

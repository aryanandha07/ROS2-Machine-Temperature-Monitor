import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    package_name = 'machine_temperature_monitor'
    pkg_share = get_package_share_directory(package_name)
    default_config = os.path.join(pkg_share, 'config', 'hardware_params.yaml')

    config_arg = DeclareLaunchArgument(
        'config_file',
        default_value=default_config,
        description='Path to hardware YAML configuration file',
    )

    serial_port_arg = DeclareLaunchArgument(
        'serial_port',
        default_value='/dev/ttyUSB0',
        description='ESP32 USB serial device path',
    )

    bridge_node = Node(
        package=package_name,
        executable='esp32_serial_bridge',
        name='esp32_serial_bridge',
        parameters=[
            LaunchConfiguration('config_file'),
            {'serial_port': LaunchConfiguration('serial_port')},
        ],
        output='screen',
    )

    monitor_node = Node(
        package=package_name,
        executable='temperature_monitor',
        name='temperature_monitor',
        parameters=[LaunchConfiguration('config_file')],
        output='screen',
    )

    actuator_node = Node(
        package=package_name,
        executable='actuator_controller',
        name='actuator_controller',
        parameters=[LaunchConfiguration('config_file')],
        output='screen',
    )

    return LaunchDescription([
        config_arg,
        serial_port_arg,
        bridge_node,
        monitor_node,
        actuator_node,
    ])

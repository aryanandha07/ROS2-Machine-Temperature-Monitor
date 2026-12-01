import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    package_name = 'machine_temperature_monitor'
    pkg_share = get_package_share_directory(package_name)
    default_config = os.path.join(pkg_share, 'config', 'simulation_params.yaml')
    dashboard_script = os.path.join(pkg_share, 'dashboard', 'app.py')
    default_db = os.path.join(os.path.expanduser('~'), '.ros2_machine_monitor', 'machine_telemetry.db')

    config_arg = DeclareLaunchArgument(
        'config_file',
        default_value=default_config,
        description='Path to simulation YAML configuration file',
    )
    db_path_arg = DeclareLaunchArgument(
        'db_path',
        default_value=default_db,
        description='Shared SQLite WAL database path for dashboard_bridge and Streamlit',
    )
    launch_dashboard_arg = DeclareLaunchArgument(
        'launch_dashboard',
        default_value='true',
        description='Launch Streamlit + Plotly real-time industrial dashboard',
    )
    enable_logger_arg = DeclareLaunchArgument(
        'enable_logger',
        default_value='true',
        description='Enable CSV evidence logger node',
    )

    sim_sensor_node = Node(
        package=package_name,
        executable='temperature_sensor',
        name='temperature_sensor',
        parameters=[LaunchConfiguration('config_file')],
        output='screen',
    )

    temp_monitor_node = Node(
        package=package_name,
        executable='temperature_monitor',
        name='temperature_monitor',
        parameters=[LaunchConfiguration('config_file')],
        output='screen',
    )

    vib_monitor_node = Node(
        package=package_name,
        executable='vibration_monitor',
        name='vibration_monitor',
        parameters=[LaunchConfiguration('config_file')],
        output='screen',
    )

    ml_node = Node(
        package=package_name,
        executable='ml_prediction_node',
        name='ml_prediction_node',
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

    dashboard_bridge_node = Node(
        package=package_name,
        executable='dashboard_bridge',
        name='dashboard_bridge',
        parameters=[{'db_path': LaunchConfiguration('db_path')}],
        output='screen',
    )

    evidence_logger_node = Node(
        package=package_name,
        executable='evidence_logger',
        name='evidence_logger',
        parameters=[LaunchConfiguration('config_file')],
        condition=IfCondition(LaunchConfiguration('enable_logger')),
        output='screen',
    )

    streamlit_proc = ExecuteProcess(
        cmd=['python3', '-m', 'streamlit', 'run', dashboard_script, '--server.headless', 'true'],
        additional_env={'MACHINE_MONITOR_DB': LaunchConfiguration('db_path')},
        condition=IfCondition(LaunchConfiguration('launch_dashboard')),
        output='screen',
    )

    return LaunchDescription([
        config_arg,
        db_path_arg,
        launch_dashboard_arg,
        enable_logger_arg,
        sim_sensor_node,
        temp_monitor_node,
        vib_monitor_node,
        ml_node,
        actuator_node,
        dashboard_bridge_node,
        evidence_logger_node,
        streamlit_proc,
    ])

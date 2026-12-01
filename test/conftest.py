"""Shared pytest fixtures for ROS 2 rclpy lifecycle management."""

import pytest
import rclpy


@pytest.fixture(scope='session')
def rclpy_init():
    if not rclpy.ok():
        rclpy.init()
    yield
    if rclpy.ok():
        rclpy.shutdown()

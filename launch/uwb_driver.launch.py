"""uwb_driver 실행용 launch 파일.

노드(uwb_serial_node)는 `config` 파라미터로 지정한 YAML을 직접 읽어
파라미터 기본값을 구성한다. 이 launch는 그 `config` 경로를 넘겨 YAML 내용을
그대로 반영하고, 개별 옵션(port/log_csv 등)은 **값을 줬을 때만** 덮어쓴다.
(값을 안 주면 YAML 값이 그대로 유지된다.)

사용 예:
    ros2 launch uwb_driver uwb_driver.launch.py
    ros2 launch uwb_driver uwb_driver.launch.py port:=/dev/ttyACM0
    ros2 launch uwb_driver uwb_driver.launch.py mode:=listener port:=/dev/ttyACM3
    ros2 launch uwb_driver uwb_driver.launch.py config:=/path/to.yaml log_csv:=true
    ros2 launch uwb_driver uwb_driver.launch.py log_level:=debug
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def _setup(context, *args, **kwargs):
    config    = LaunchConfiguration('config').perform(context)
    mode      = LaunchConfiguration('mode').perform(context)
    port      = LaunchConfiguration('port').perform(context)
    baud      = LaunchConfiguration('baud').perform(context)
    topic     = LaunchConfiguration('topic').perform(context)
    log_csv   = LaunchConfiguration('log_csv').perform(context)
    log_level = LaunchConfiguration('log_level').perform(context)

    # config는 항상 넘긴다 → 노드가 이 YAML을 읽어 나머지 파라미터를 채운다.
    params = {'config': config}

    # 아래 옵션들은 빈 값이 아니면(=사용자가 지정하면) YAML 값을 덮어쓴다.
    if mode:
        params['mode'] = mode
    if port:
        params['port'] = port
    if baud:
        params['baud'] = int(baud)
    if topic:
        params['topic'] = topic
    if log_csv:
        params['log_csv'] = log_csv.lower() in ('1', 'true', 'yes', 'on')

    # --log-level 은 파라미터가 아니라 노드의 --ros-args 로 넘어간다.
    ros_args = ['--log-level', log_level] if log_level else []

    return [Node(
        package='uwb_driver',
        executable='uwb_serial_node.py',
        name='uwb_serial_node',
        output='screen',
        emulate_tty=True,
        parameters=[params],
        ros_arguments=ros_args,
    )]


def generate_launch_description():
    default_config = os.path.join(
        get_package_share_directory('uwb_driver'), 'config', 'uwb_driver.yaml')

    return LaunchDescription([
        DeclareLaunchArgument(
            'config', default_value=default_config,
            description='파라미터 YAML 경로 (노드가 직접 읽음)'),
        DeclareLaunchArgument(
            'mode', default_value='',
            description='tag | listener 오버라이드 (빈 값이면 YAML 값 사용)'),
        DeclareLaunchArgument(
            'port', default_value='',
            description='시리얼 포트 오버라이드 (빈 값이면 YAML 값 사용)'),
        DeclareLaunchArgument(
            'baud', default_value='',
            description='보드레이트 오버라이드 (빈 값이면 YAML 값 사용)'),
        DeclareLaunchArgument(
            'topic', default_value='',
            description='퍼블리시 토픽 오버라이드 (빈 값이면 YAML 값 사용)'),
        DeclareLaunchArgument(
            'log_csv', default_value='',
            description='CSV 로깅 on/off 오버라이드 (빈 값이면 YAML/기본값 사용)'),
        DeclareLaunchArgument(
            'log_level', default_value='',
            description='노드 로그 레벨: debug|info|warn|error|fatal (빈 값이면 info)'),
        OpaqueFunction(function=_setup),
    ])

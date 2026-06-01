# uwb_driver

## Scripts

### extract_uwb_csv_from_bag.py

rosbag2에서 `/uwb/range` 토픽을 CSV로 추출하는 스크립트.

**실행 방법**

`rospython` alias (ROS 2 환경이 소싱된 Python)를 사용해야 함:

```bash
# 기본 (CSV는 bag 폴더 안에 uwb_range.csv로 저장됨)
rospython scripts/extract_uwb_csv_from_bag.py <bag_폴더_경로>

# 출력 경로 직접 지정
rospython scripts/extract_uwb_csv_from_bag.py <bag_폴더_경로> -o /path/to/output.csv

# 다른 토픽 추출
rospython scripts/extract_uwb_csv_from_bag.py <bag_폴더_경로> --topic /uwb/range
```

**주의사항**

- `<bag_폴더_경로>`는 `metadata.yaml`이 있는 **폴더**를 지정 (`.db3` 파일 경로가 아님)
- `rosbag2_py`, `rclpy` 등 ROS 2 패키지가 필요하므로 반드시 `rospython`으로 실행
- 일반 `python3`이나 venv의 Python으로는 ROS 2 패키지를 찾지 못할 수 있음

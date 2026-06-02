std_msgs/Header header
uint32 seq_num
string tag_id

int32[]   anchor_ids      # anchor IDs included in this measurement
float32[] dist            # measured distance (original unit, default: cm)
float32[] corrected_dist  # ranging-error corrected distance (same unit)
bool[]    is_nlos         # true = NLOS detected
float32[] nlos_conf       # NLOS confidence: 0.0 = certain LOS, 1.0 = certain NLOS

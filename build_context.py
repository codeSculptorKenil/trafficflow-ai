"""Bundle cleaned station observations for the dashboard's historical comparisons."""
import argparse
from pathlib import Path
from train import INPUTS, ROOT, prepare


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    data, _ = prepare(parser.parse_args().csv)
    data["temp_c"] = data.temp_c.round(4)
    data[[*INPUTS, "traffic_volume"]].to_csv(
        ROOT / "station_history.csv.gz", index=False, compression={"method": "gzip", "mtime": 0}
    )

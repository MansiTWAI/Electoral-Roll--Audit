import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cv2
from app.services.card_detector import detect_voter_cards, draw_detection_preview

def main() -> None:
    parser = argparse.ArgumentParser(); parser.add_argument("image", type=Path); args = parser.parse_args()
    image = cv2.imread(str(args.image))
    if image is None: raise SystemExit("Could not read image")
    boxes = detect_voter_cards(image); output = Path("debug_detected_cards.png"); draw_detection_preview(image, boxes, output)
    print(f"Number of cards detected: {len(boxes)}")
    for i, box in enumerate(boxes, 1): print(i, (box.x, box.y, box.width, box.height))
    print(f"Preview: {output.resolve()}")
if __name__ == "__main__": main()

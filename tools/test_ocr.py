import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cv2
from app.services.image_preprocessor import preprocess_for_ocr
from app.services.normalization import normalize_voter
from app.services.ocr_service import run_ocr
from app.services.validation import validate_voter
from app.services.voter_parser import parse_voter_card

def main() -> None:
    parser=argparse.ArgumentParser(); parser.add_argument("image",type=Path); args=parser.parse_args(); image=cv2.imread(str(args.image))
    if image is None: raise SystemExit("Could not read image")
    segments=run_ocr(preprocess_for_ocr(image)); print("Raw OCR:"); print("\n".join(x.text for x in segments)); print("\nStructured:")
    for key,value in validate_voter(normalize_voter(parse_voter_card(segments))).items():
        if key != "confidences": print(f"{key}: {value}")
if __name__ == "__main__": main()

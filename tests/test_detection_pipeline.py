from pathlib import Path
import cv2
import numpy as np
import pymupdf

from app.services.card_detector import CardBox, _row_major, detect_voter_cards
from app.services.pdf_service import inspect_pdf, render_pages


def synthetic_grid() -> np.ndarray:
    image=np.full((2400,1800,3),255,np.uint8)
    for row in range(4):
        for column in range(3):
            x=30+column*590; y=120+row*520
            cv2.rectangle(image,(x,y),(x+540,y+430),(0,0,0),5)
            cv2.putText(image,str(row*3+column+1),(x+30,y+80),cv2.FONT_HERSHEY_SIMPLEX,2,(0,0,0),4)
    return image


def test_row_major_ordering():
    boxes=[CardBox(600,100,100,100),CardBox(10,300,100,100),CardBox(10,105,100,100),CardBox(600,295,100,100)]
    assert [(box.x,box.y) for box in _row_major(boxes,20)] == [(10,105),(600,100),(10,300),(600,295)]


def test_generated_image_pdf_render_and_detection(tmp_path: Path):
    ok,encoded=cv2.imencode(".png",synthetic_grid()); assert ok
    pdf=tmp_path/"grid.pdf"; document=pymupdf.open(); page=document.new_page(width=600,height=800); page.insert_image(page.rect,stream=encoded.tobytes()); document.save(pdf); document.close()
    assert inspect_pdf(pdf) == 1
    rendered=list(render_pages(pdf,tmp_path/"pages",216))[0][1]
    boxes=detect_voter_cards(cv2.imread(str(rendered)))
    assert len(boxes) == 12
    assert [box.x for box in boxes[:3]] == sorted(box.x for box in boxes[:3])

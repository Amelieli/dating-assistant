#!/usr/bin/env python3
"""
Blur/mosaic faces in an image for privacy.
Uses OpenCV's Haar cascade for face detection.
"""

import cv2
import numpy as np
from pathlib import Path
import sys


def pixelate_region(image, x, y, w, h, pixel_size=15):
    """Apply pixelation (mosaic) effect to a region."""
    # Extract the region
    roi = image[y:y+h, x:x+w]
    
    # Resize down then back up to create pixelation
    small = cv2.resize(roi, (pixel_size, pixel_size), interpolation=cv2.INTER_LINEAR)
    pixelated = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
    
    # Put it back
    image[y:y+h, x:x+w] = pixelated
    return image


def blur_faces(input_path: str, output_path: str = None, pixel_size: int = 12):
    """
    Detect and blur all faces in an image.
    
    Args:
        input_path: Path to input image
        output_path: Path for output (default: input_blurred.png)
        pixel_size: Size of mosaic pixels (smaller = more blur)
    """
    # Load image
    image = cv2.imread(input_path)
    if image is None:
        print(f"Error: Could not load image from {input_path}")
        return None
    
    # Convert to grayscale for detection
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    
    # Load face detector (Haar cascade)
    cascade_path = cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
    face_cascade = cv2.CascadeClassifier(cascade_path)
    
    # Also load profile face detector for side views
    profile_path = cv2.data.haarcascades + 'haarcascade_profileface.xml'
    profile_cascade = cv2.CascadeClassifier(profile_path)
    
    # Detect faces with different scale factors for better detection
    faces = []
    
    # Frontal faces - try multiple scale factors
    for scale in [1.1, 1.2, 1.3]:
        detected = face_cascade.detectMultiScale(
            gray, 
            scaleFactor=scale, 
            minNeighbors=4,
            minSize=(30, 30)
        )
        faces.extend(detected.tolist() if len(detected) > 0 else [])
    
    # Profile faces (left-facing)
    profiles = profile_cascade.detectMultiScale(
        gray,
        scaleFactor=1.1,
        minNeighbors=4,
        minSize=(30, 30)
    )
    faces.extend(profiles.tolist() if len(profiles) > 0 else [])
    
    # Profile faces (right-facing - flip image)
    gray_flipped = cv2.flip(gray, 1)
    profiles_right = profile_cascade.detectMultiScale(
        gray_flipped,
        scaleFactor=1.1,
        minNeighbors=4,
        minSize=(30, 30)
    )
    # Convert coordinates back to original orientation
    img_width = gray.shape[1]
    for (x, y, w, h) in profiles_right:
        faces.append([img_width - x - w, y, w, h])
    
    # Remove duplicates (faces detected by multiple scales)
    unique_faces = []
    for face in faces:
        x, y, w, h = face
        is_duplicate = False
        for uf in unique_faces:
            ux, uy, uw, uh = uf
            # Check if centers are close
            if abs((x + w/2) - (ux + uw/2)) < w/2 and abs((y + h/2) - (uy + uh/2)) < h/2:
                is_duplicate = True
                break
        if not is_duplicate:
            unique_faces.append(face)
    
    print(f"Detected {len(unique_faces)} faces")
    
    # Apply mosaic to each face
    for (x, y, w, h) in unique_faces:
        # Expand region slightly to cover more of the face
        padding = int(w * 0.15)
        x = max(0, x - padding)
        y = max(0, y - padding)
        w = min(image.shape[1] - x, w + 2 * padding)
        h = min(image.shape[0] - y, h + 2 * padding)
        
        image = pixelate_region(image, x, y, w, h, pixel_size)
    
    # Generate output path if not provided
    if output_path is None:
        p = Path(input_path)
        output_path = str(p.parent / f"{p.stem}_blurred{p.suffix}")
    
    # Save result
    cv2.imwrite(output_path, image)
    print(f"Saved blurred image to: {output_path}")
    
    return output_path


def manual_blur_regions(input_path: str, output_path: str = None, pixel_size: int = 10):
    """
    Manually blur predefined regions (for when auto-detection misses faces).
    Based on the screenshot layout with 4 profile cards.
    """
    image = cv2.imread(input_path)
    if image is None:
        print(f"Error: Could not load image from {input_path}")
        return None
    
    h, w = image.shape[:2]
    
    # Define approximate face regions based on the 4-card layout
    # These are rough estimates - adjust as needed
    card_width = w // 4
    
    # For each of the 4 main profile cards, blur the main photo area
    # Main photos are roughly in the left 2/3 of each card, top portion
    regions = [
        # Card 1 (Eric) - main photo and side photos
        (20, 270, 180, 220),   # Main face
        (200, 270, 80, 100),   # Side photo 1
        
        # Card 2 (Billy Shayne) - main photo and side photos  
        (345, 270, 180, 220),  # Main face
        (530, 270, 80, 100),   # Side photo 1
        (530, 380, 80, 100),   # Side photo 2
        
        # Card 3 (Mark) - main photo and side photos
        (675, 270, 180, 220),  # Main face
        (860, 270, 80, 100),   # Side photo 1
        (860, 380, 80, 100),   # Side photo 2
        
        # Card 4 (John) - main photo and side photos
        (1000, 270, 180, 220), # Main face
        (1185, 270, 80, 100),  # Side photo 1
        (1185, 380, 80, 100),  # Side photo 2
    ]
    
    for (x, y, rw, rh) in regions:
        if x + rw <= w and y + rh <= h:
            image = pixelate_region(image, x, y, rw, rh, pixel_size)
    
    if output_path is None:
        p = Path(input_path)
        output_path = str(p.parent / f"{p.stem}_blurred{p.suffix}")
    
    cv2.imwrite(output_path, image)
    print(f"Saved blurred image to: {output_path}")
    return output_path


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python blur_faces.py <image_path> [output_path]")
        print("       python blur_faces.py <image_path> --manual")
        sys.exit(1)
    
    input_path = sys.argv[1]
    
    if len(sys.argv) > 2 and sys.argv[2] == "--manual":
        manual_blur_regions(input_path)
    else:
        output_path = sys.argv[2] if len(sys.argv) > 2 else None
        blur_faces(input_path, output_path)

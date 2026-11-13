"""Compare reversible page preparation and grid detection without approving answers."""
import argparse
from import_official import local_path, sha, write_json
from batch_official import peaks


def main():
    import cv2
    import numpy as np
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bank',default='full-bank')
    parser.add_argument('--out',required=True,help='New directory beneath database/generated')
    parser.add_argument('--pages',nargs='+',type=int,default=[1,2,8,11])
    args=parser.parse_args();bank=local_path(args.bank);out=local_path(args.out)
    out.mkdir(parents=True,exist_ok=False)
    audit=[]
    def line_count(gray):
        binary=cv2.threshold(gray,180,255,cv2.THRESH_BINARY_INV)[1]
        horizontal=cv2.morphologyEx(binary,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(150,1)))
        width=gray.shape[1]
        return len(peaks(np.count_nonzero(horizontal[:,int(width*.21):int(width*.65)],axis=1),width*.20))
    for page in args.pages:
        source=bank/'key'/f'page-{page:02}.png'
        original=cv2.imread(str(source),cv2.IMREAD_GRAYSCALE)
        if original is None:raise ValueError(f'Missing scan: {source}')
        height,width=original.shape
        binary=cv2.threshold(original,180,255,cv2.THRESH_BINARY_INV)[1]
        lines=cv2.HoughLinesP(binary,1,np.pi/180,threshold=100,minLineLength=int(width*.3),maxLineGap=20)
        angles=[]
        for x0,y0,x1,y1 in ([] if lines is None else lines.reshape(-1,4)):
            angle=float(np.degrees(np.arctan2(y1-y0,x1-x0)))
            if abs(angle)<3:angles.append(angle)
        angle=float(np.median(angles)) if angles else 0.
        matrix=cv2.getRotationMatrix2D((width/2,height/2),angle,1)
        deskew=cv2.warpAffine(original,matrix,(width,height),borderValue=255)
        contrast=cv2.createCLAHE(clipLimit=2.,tileGridSize=(8,8)).apply(deskew)
        profiles={'original':original,'deskew':deskew,
                  'deskew_clahe_otsu':cv2.threshold(contrast,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1],
                  'deskew_clahe_adaptive':cv2.adaptiveThreshold(contrast,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY,31,11)}
        counts={}
        for name,image in profiles.items():
            cv2.imwrite(str(out/f'page-{page:02}-{name}.png'),image)
            counts[name]=line_count(image)
        audit.append({'page':page,'source_sha256':sha(source),'angle_degrees':angle,
                      'matrix_original_to_processed':matrix.tolist(),
                      'matrix_processed_to_original':cv2.invertAffineTransform(matrix).tolist(),
                      'detected_horizontal_lines':counts})
    write_json(out/'audit.json',{'pages':audit,'automatic_confirmation_enabled':False,
                               'limitation':'Line counts measure detection only, not segmentation accuracy or correct answers.'})
    print(out/'audit.json')


if __name__=='__main__':main()

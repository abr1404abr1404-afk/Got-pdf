import unittest
import cv2
import numpy as np
from image_cleanup import (preview_text_removal, stage_text_removal, validate_staged_text_removal,\n                           stage_text_replacement, validate_staged_text_replacement)

class ImageCleanupTests(unittest.TestCase):
    def test_flat_background_and_source_unchanged(self):
        image=np.full((120,260,3),248,np.uint8); cv2.putText(image,"TEST",(35,82),cv2.FONT_HERSHEY_SIMPLEX,1.5,(15,15,15),3,cv2.LINE_AA); original=image.copy()
        preview,info=preview_text_removal(image,[25,35,180,95]); self.assertTrue(np.array_equal(image,original)); self.assertGreater(info["mask_pixels"],0); self.assertLess(info["mask_ratio"],0.38); self.assertEqual(preview.shape,image.shape); self.assertIn("review_required",info); self.assertIn("selection_edge_ink_ratio",info); self.assertIsInstance(info["risk_flags"],list)
    def test_other_region_untouched(self):
        image=np.full((140,300,3),245,np.uint8); cv2.putText(image,"FIRST",(20,55),cv2.FONT_HERSHEY_SIMPLEX,1.0,(0,0,0),2,cv2.LINE_AA); cv2.putText(image,"SECOND",(20,115),cv2.FONT_HERSHEY_SIMPLEX,1.0,(0,0,0),2,cv2.LINE_AA)
        preview,info=preview_text_removal(image,[10,20,160,70]); self.assertTrue(np.array_equal(preview[:20],image[:20])); self.assertTrue(np.array_equal(preview[70:],image[70:])); self.assertTrue(np.array_equal(preview[:,:10],image[:,:10])); self.assertTrue(np.array_equal(preview[:,160:],image[:,160:])); self.assertEqual(info["scope"],"selected_region_only")
    def test_texture_mask_not_whole_rectangle(self):
        image=np.full((130,280,3),242,np.uint8)
        for y in range(0,130,5): image[y:y+1]=215
        cv2.putText(image,"TEXT",(35,88),cv2.FONT_HERSHEY_SIMPLEX,1.4,(5,5,5),3,cv2.LINE_AA)
        preview,info=preview_text_removal(image,[25,35,190,100]); self.assertLess(info["mask_ratio"],0.38)
        changed=np.count_nonzero(np.any(preview[35:100,25:190]!=image[35:100,25:190],axis=2)); self.assertLess(changed,65*165*0.55)
    def test_bbox_clipping_and_outside_rejection(self):
        image=np.full((50,80,3),255,np.uint8); cv2.putText(image,"A",(2,35),cv2.FONT_HERSHEY_SIMPLEX,0.8,(0,0,0),2,cv2.LINE_AA)
        _,info=preview_text_removal(image,[-5,5,45,45]); self.assertEqual(info["bbox"][0],0)
        with self.assertRaises(ValueError): preview_text_removal(image,[100,100,120,120])
    def test_staged_preview_is_bound_to_source_and_does_not_persist(self):
        image=np.full((120,260,3),248,np.uint8)
        cv2.putText(image,"TEST",(35,82),cv2.FONT_HERSHEY_SIMPLEX,1.5,(15,15,15),3,cv2.LINE_AA)
        original=image.copy()
        stage=stage_text_removal(image,[25,35,180,95])
        self.assertTrue(np.array_equal(image,original))
        self.assertFalse(stage["persisted"])
        self.assertTrue(stage["outside_region_unchanged"])
        result=validate_staged_text_removal(stage,image)
        self.assertTrue(result["valid"])
        self.assertEqual(result["source_sha256"],stage["source_sha256"])

    def test_staged_preview_rejects_stale_source_and_tampered_candidate(self):
        image=np.full((120,260,3),248,np.uint8)
        cv2.putText(image,"TEST",(35,82),cv2.FONT_HERSHEY_SIMPLEX,1.5,(15,15,15),3,cv2.LINE_AA)
        stage=stage_text_removal(image,[25,35,180,95])
        changed=image.copy()
        changed[0,0]=0
        with self.assertRaisesRegex(ValueError,"source image changed"):
            validate_staged_text_removal(stage,changed)
        stage["candidate_image"][0,0]=0
        with self.assertRaisesRegex(ValueError,"candidate was modified"):
            validate_staged_text_removal(stage,image)


    def test_staged_raster_text_replacement_is_local_and_non_persistent(self):
        from pathlib import Path
        from PIL import features
        if not features.check_feature("raqm"):
            self.skipTest("Pillow libraqm is not available")
        candidates = [
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansArabicUI-Regular.ttf"),
        ]
        font = next((item for item in candidates if item.is_file()), None)
        if font is None:
            self.skipTest("No local Arabic-capable font installed")
        image = np.full((140, 320, 3), 248, np.uint8)
        cv2.putText(image, "OLD", (65, 88), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (15, 15, 15), 3)
        original = image.copy()
        stage = stage_text_replacement(
            image, [45, 35, 245, 110], "نص جديد", font,
            font_size=24, allow_risky_preview=True,
        )
        self.assertTrue(np.array_equal(image, original))
        self.assertFalse(stage["persisted"])
        self.assertEqual(stage["operation"], "raster_text_replacement_preview")
        self.assertEqual(stage["replacement_text"], "نص جديد")
        self.assertTrue(stage["outside_region_unchanged"])
        result = validate_staged_text_replacement(stage, image)
        self.assertTrue(result["valid"])
        self.assertTrue(np.array_equal(stage["candidate_image"][:35], image[:35]))
        self.assertTrue(np.array_equal(stage["candidate_image"][110:], image[110:]))
        self.assertTrue(np.array_equal(stage["candidate_image"][:, :45], image[:, :45]))
        self.assertTrue(np.array_equal(stage["candidate_image"][:, 245:], image[:, 245:]))

    def test_staged_replacement_rejects_stale_source_and_tampered_candidate(self):
        from pathlib import Path
        from PIL import features
        if not features.check_feature("raqm"):
            self.skipTest("Pillow libraqm is not available")
        candidates = [
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
        ]
        font = next((item for item in candidates if item.is_file()), None)
        if font is None:
            self.skipTest("No local Arabic-capable font installed")
        image = np.full((140, 320, 3), 248, np.uint8)
        cv2.putText(image, "OLD", (65, 88), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (15, 15, 15), 3)
        stage = stage_text_replacement(image, [45, 35, 245, 110], "بديل", font,
                                       font_size=24, allow_risky_preview=True)
        changed = image.copy()
        changed[0, 0] = 0
        with self.assertRaisesRegex(ValueError, "source image changed"):
            validate_staged_text_replacement(stage, changed)
        stage["candidate_image"][0, 0] = 0
        with self.assertRaisesRegex(ValueError, "candidate was modified"):
            validate_staged_text_replacement(stage, image)

    def test_invalid_method_and_bbox(self):
        image=np.full((60,100,3),255,np.uint8); cv2.putText(image,"A",(10,42),cv2.FONT_HERSHEY_SIMPLEX,1.0,(0,0,0),2,cv2.LINE_AA)
        with self.assertRaises(ValueError): preview_text_removal(image,[1,1,80,50],"unknown")
        with self.assertRaises(ValueError): preview_text_removal(image,[1,2,3])

if __name__=="__main__": unittest.main()
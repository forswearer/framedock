import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from framedock.region import RegionSelector


class RegionSelectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def make_selector(self,width=400,height=300):
        image=QImage(width*2,height*2,QImage.Format_RGB32);image.fill(QColor('#335577'))
        selector=RegionSelector(self.app.primaryScreen(),image)
        selector.resize(width,height);selector.show();self.app.processEvents()
        return selector

    def test_drag_crops_the_selected_area_at_native_scale(self):
        selector=self.make_selector();result={}
        selector.selected.connect(lambda image:result.update(image=image))
        QTest.mousePress(selector,Qt.LeftButton,pos=QPoint(50,40))
        QTest.mouseMove(selector,QPoint(250,190))
        QTest.mouseRelease(selector,Qt.LeftButton,pos=QPoint(250,190))
        self.app.processEvents()
        self.assertIn('image',result)
        self.assertLessEqual(abs(result['image'].width()-400),3)
        self.assertLessEqual(abs(result['image'].height()-300),3)
        selector.close()

    def test_escape_cancels_without_a_selection(self):
        selector=self.make_selector();cancelled=[]
        selector.cancelled.connect(lambda:cancelled.append(True))
        QTest.keyClick(selector,Qt.Key_Escape)
        self.app.processEvents()
        self.assertTrue(cancelled)
        selector.close()


if __name__=='__main__':unittest.main()

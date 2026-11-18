// Isolated browser harness: API responses are intercepted, never forwarded.
import {createRoot} from 'react-dom/client';
import {TheoryPage} from '../src/components/TheoryPage';
import {Layout} from '../src/components/Layout';
import '../src/styles.css';
import '../src/redesign.css';
import '../src/categories.css';
import '../src/screens.css';
import '../src/learning.css';
import '../src/carousel.css';
import '../src/header.css';
import '../src/exam.css';
import '../src/theory.css';
import '../src/appearance.css';
createRoot(document.getElementById('root')!).render(<Layout tab="Теорія" onTab={()=>{}} onHome={()=>{}}><TheoryPage/></Layout>);

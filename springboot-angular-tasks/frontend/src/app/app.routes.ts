import { Routes } from '@angular/router';
import { Board } from './tasks/board/board';

export const routes: Routes = [
  { path: '', component: Board, title: 'Task Board' },
  { path: '**', redirectTo: '' },
];

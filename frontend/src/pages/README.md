# pages

These are the screens `App.tsx` mounts: Home, Graph and Tutor for everyone, and Admin for the admin. They share `Layout` for the nav. Data comes from `api.ts`.

`HomePage.tsx` is `/` and is public. It says what OpenBook is, counts the ready books and mapped concepts, and links to the graph. A visitor sees the sign-in card (`components/SignInCard`, which also shows a failed sign-in's `?error=`) and the book titles. A signed-in person gets a question field that opens the Tutor with that question.

`GraphPage.tsx` is `/graph` and is public. It fills the window beside the menu and draws the most-mentioned concepts with `GraphCanvas`, with the search box, a hint line and the concept panel floating over it. A search box finds a concept. Clicking one opens a panel on the right (× or Escape closes it) with its description, books, short excerpts with page numbers, and connected concepts. Open page shows the PDF where the person may see it. A signed-in person can jump to the Tutor to learn that concept.

`TutorPage.tsx` is `/tutor` and needs a sign-in. Its tabs are Learn, Quiz, Flashcards and Books, kept in `?tab=`. The first three live in `components/tutor`; Books is `components/admin/BookManager`: study a book, preview a PDF the person may open, sign up for flashcards. `/study`, `/quiz`, `/flashcards` and `/library` redirect to the matching tab, and `?q=` and `?document=` carry over.

`PdfPage.tsx` is `/pdf/<book id>?page=N` and needs a sign-in. It shows one book's PDF at that page. Flashcard emails link to it.

`AdminPage.tsx` is `/admin`, for the admin only; anyone else is sent to Home. It shows `BookManager` with its admin controls (upload, delete, PDF sharing, flashcard signup) and the Database section (`components/admin/DatabasePanel`).

There is no login page. `/login` redirects to Home, keeping `?error=`.

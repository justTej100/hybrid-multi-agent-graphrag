type Props = { chapter: string; title: string };

/** The opening of a page: a chapter line over the title. */
export default function PageHead({ chapter, title }: Props) {
  return (
    <header>
      <p className="chap">{chapter}</p>
      <h1 className="page-title">{title}</h1>
    </header>
  );
}

type Props = { chapter: string; title: string };

export default function PageHead({ chapter, title }: Props) {
  return (
    <header>
      <p className="chap">{chapter}</p>
      <h1 className="page-title">{title}</h1>
    </header>
  );
}

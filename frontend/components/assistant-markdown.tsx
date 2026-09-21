import Markdown from "react-markdown";

export function AssistantMarkdown({children, className = ""}: {children: string; className?: string}) {
  return <div className={`break-words leading-relaxed [&_p]:whitespace-pre-wrap [&_p+p]:mt-3 [&_strong]:font-bold [&_ul]:list-disc [&_ol]:list-decimal [&_ul]:pl-6 [&_ol]:pl-6 [&_li]:my-2 [&_h1]:text-xl [&_h2]:text-lg [&_h3]:text-base [&_h1]:font-bold [&_h2]:font-bold [&_h3]:font-bold [&_h1]:my-3 [&_h2]:my-3 [&_h3]:my-3 [&_code]:rounded [&_code]:bg-violet-500/10 [&_code]:px-1 [&_code]:text-sm [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-violet-500/5 [&_pre]:p-3 [&_blockquote]:border-l-2 [&_blockquote]:border-violet-400 [&_blockquote]:pl-3 [&_hr]:my-4 ${className}`}>
    <Markdown skipHtml components={{
      a: ({href, children}) => <a href={href} target="_blank" rel="noopener noreferrer" className="text-violet-500 underline">{children}</a>,
      img: ({alt}) => <span>{alt}</span>,
    }}>{children}</Markdown>
  </div>;
}

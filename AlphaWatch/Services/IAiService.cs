namespace AlphaWatch.Services
{
    public interface IAiService
    {

        Task<string> AskAsync(string prompt, CancellationToken ct = default);
        Task<ChatResponse> ChatAsync(IReadOnlyList<ChatMessage> messages, CancellationToken ct = default);
    }
}

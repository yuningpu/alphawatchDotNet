namespace AlphaWatch.Services;

public class AiProviderOptions
{
    public string BaseUrl { get; set; } = "";
    public string ChatPath { get; set; } = "chat/completions";
    public string ApiKey { get; set; } = "";
    public string Model { get; set; } = "";
    public string? ReasoningEffort { get; set; }
    public bool WebSearch { get; set; }
}
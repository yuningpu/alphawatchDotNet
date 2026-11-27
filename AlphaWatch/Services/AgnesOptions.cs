namespace AlphaWatch.Services
{
    public class AgnesOptions
    {
        public string BaseUrl { get; set; } = "https://apihub.agnes-ai.com/";
        public string ApiKey { get; set; } = "";
        public string Model { get; set; } = "agnes-3.0-flash";
    }
}
